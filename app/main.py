import json
from collections import deque
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Column, Date, Integer, MetaData, String, Table, create_engine, text

ROOT = Path(__file__).parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_chat_model: str = "openai/gpt-6-luna"
    ai_max_tokens: int = 500
    ai_history_limit: int = 10
    ai_rate_limit: int = 10
    ai_daily_limit: int = 100
    database_url: str = "sqlite:///data/torque.db"


cfg = Settings()
services = json.loads((ROOT / "data/services.json").read_text("utf8"))
company = json.loads((ROOT / "data/company.json").read_text("utf8"))
ids = {s["id"] for s in services}
prompt = (ROOT / "prompts/assistant.txt").read_text("utf8")
engine = create_engine(cfg.database_url)
metadata = MetaData()
bookings = Table("bookings", metadata, Column("id", Integer, primary_key=True),
                 Column("day", Date), *(Column(k, String) for k in
                 ("name", "phone", "car", "service", "comment")))
usage = Table("usage", metadata, Column("day", Date, primary_key=True), Column("calls", Integer))


def today():
    return datetime.now(ZoneInfo("Asia/Yekaterinburg")).date()


@asynccontextmanager
async def lifespan(app):
    Path("data").mkdir(exist_ok=True)
    metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
templates = Jinja2Templates(directory=ROOT / "templates")
recent = deque()


@app.middleware("http")
async def limits(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit() or len(size) > 5 or int(size) > 32000:
            return JSONResponse({"detail": "Слишком большой запрос."}, 413)
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"detail": "Ожидается JSON."}, 415)
        now = monotonic()
        while recent and recent[0][0] <= now - 60:
            recent.popleft()
        key = (request.client.host, request.url.path)
        limit = cfg.ai_rate_limit if request.url.path == "/api/chat" else 5
        if len(recent) >= 600 or sum(k == key for _, k in recent) >= limit:
            return JSONResponse({"detail": "Слишком много запросов. Подождите минуту."}, 429)
        recent.append((now, key))
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Проверьте заполнение полей и формат данных."}, 422)


@app.get("/")
def index(request: Request):
    return render(request, "index.html")


@app.get("/services")
def prices(request: Request):
    return render(request, "services.html")


@app.get("/about")
def about(request: Request):
    return render(request, "about.html")


@app.get("/contacts")
def contacts(request: Request):
    return render(request, "contacts.html")


def render(request: Request, template: str):
    return templates.TemplateResponse(request=request, name=template, context={
        "company": company, "services": services, "start": today(), "end": today()+timedelta(days=90),
        "online": bool(cfg.openrouter_api_key.get_secret_value())})


@app.get("/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1 FROM bookings LIMIT 1"))
    return {"status": "ok"}


class Booking(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=60)
    phone: str = Field(pattern=r"^(\+7|8)[0-9]{10}$")
    car: str = Field(min_length=2, max_length=80)
    day: date
    service: str
    comment: str = Field(default="", max_length=500)


@app.post("/api/bookings", status_code=201)
def book(data: Booking):
    if data.service not in ids or not today() <= data.day <= today()+timedelta(days=90):
        raise HTTPException(422, "Проверьте услугу и дату визита.")
    with engine.begin() as conn:
        conn.execute(bookings.insert(), data.model_dump())
    return {"saved": True}


class Message(BaseModel):
    question: str = Field(min_length=1, max_length=700)
    answer: str = Field(min_length=1, max_length=1500)


class Chat(BaseModel):
    history: list[Message] = Field(default_factory=list, max_length=10)
    question: str = Field(min_length=1, max_length=700)


class Reply(BaseModel):
    reply: str = Field(min_length=1, max_length=1500)
    service: str = ""
    car: str = Field(default="", max_length=80)
    day: str = ""


@app.post("/api/chat")
async def chat(data: Chat):
    key = cfg.openrouter_api_key.get_secret_value()
    if not key:
        raise HTTPException(503, "Чат пока не подключён. Оставьте заявку через форму.")
    with engine.begin() as conn:
        conn.execute(text("INSERT OR IGNORE INTO usage VALUES (:day, 0)"), {"day": today()})
        result = conn.execute(usage.update().where(usage.c.day == today(),
                              usage.c.calls < cfg.ai_daily_limit).values(calls=usage.c.calls+1))
        if not result.rowcount:
            raise HTTPException(429, "Лимит чата на сегодня исчерпан. Перейдите к заявке.")
    reference = json.dumps([company, services], ensure_ascii=False)
    messages = [{"role":"system", "content": f"{prompt}\nСегодня {today()}. {reference}"}]
    for item in data.history[-max(1, cfg.ai_history_limit // 2):]:
        messages.extend([{"role":"user", "content":item.question},
                         {"role":"assistant", "content":item.answer}])
    messages.append({"role":"user", "content":data.question})
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.post("https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={"model":cfg.openrouter_chat_model, "messages":messages,
                      "max_tokens":cfg.ai_max_tokens, "response_format":{"type":"json_object"}})
            response.raise_for_status()
            raw = response.json()["choices"][0]["message"]["content"]
            answer = Reply.model_validate_json(raw)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(502, "Не удалось получить ответ. Попробуйте позже или перейдите к заявке.") from None
    if answer.service not in ids:
        answer.service = ""
    return answer
