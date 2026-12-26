import json
import re
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine

from app import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "engine", create_engine(f"sqlite:///{tmp_path / 'test.db'}"))
    monkeypatch.setattr(main.cfg, "openrouter_api_key", SecretStr(""))
    main.recent.clear()
    with TestClient(main.app) as test:
        yield test


def test_page(client):
    assert client.get("/health").json() == {"status": "ok"}
    page = client.get("/").text
    assert 'href="/services"' in page and 'data-group=' not in page
    assert 'class="hint"' not in page and "Популярные услуги" not in page
    prices = client.get("/services")
    assert prices.status_code == 200
    for service in main.services:
        assert f'data-book="{service["id"]}"' in prices.text
        assert service["detail"] in prices.text
    about = client.get("/about")
    contacts = client.get("/contacts")
    assert about.status_code == contacts.status_code == 200
    assert "www.google.com/maps?q=56.805481,60.630362" in contacts.text
    assert "hall.webp" in about.text and "bay.webp" in page
    for html in (page, prices.text, about.text, contacts.text):
        assert html.count('aria-current="page"') == 1
        for path in ("/", "/services", "/about", "/contacts"):
            assert f'href="{path}"' in html
        assert 'id="chat"' in html and 'id="booking"' in html
        assert "Наши работы" not in html and "Отзывы" not in html
    assert client.get("/.env").status_code == 404
    assert client.get("/api/bookings").status_code == 405
    assert client.post("/api/chat", json={"question": "ТО"}).status_code == 503


def test_booking(client):
    data = dict(day=str(main.today()), car="Kia Rio", phone="+70000000000",
                name="Тест", service="oil")
    for bad in [dict(phone="abc"), dict(day=str(main.today()-timedelta(days=1))),
                dict(service="invalid")]:
        assert client.post("/api/bookings", json=data | bad).status_code == 422
    assert client.post("/api/bookings", json=data).status_code == 201
    with main.engine.connect() as conn:
        assert conn.execute(main.bookings.select()).one().car == data["car"]


def test_vehicle_prices(client):
    page = client.get("/").text
    assert client.get("/static/cutaway.webp").status_code == 200
    offers = dict(re.findall(r'<button class="offer" data-book="(\w+)"[^>]*>.*?<b>(.*?)</b>', page, re.S))
    assert set(offers) == {"oil", "brakes", "scan", "suspension", "tires"}
    assert set(re.findall(r'data-part="(\w+)"', page)) == set(offers)
    assert set(re.findall(r'data-highlight="(\w+)"', page)) == set(offers)
    prices = client.get("/services").text
    for key, price in offers.items():
        service = next(s for s in main.services if s["id"] == key)
        assert price.replace("\u00a0", "") == f'от {service["price"]} ₽'
        assert price in prices


def test_chat(client, monkeypatch):
    async def mock_post(self, url, headers, json):
        assert headers["Authorization"] == "Bearer fake"
        assert "Замена масла" in json["messages"][0]["content"]
        assert json["messages"][-2]["content"] == "Какая машина?"
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices":[{"message":{"content":content}}]})

    content = json.dumps(dict(reply="От 1400 ₽", service="oil", car="Kia Rio"))
    monkeypatch.setattr(main.cfg, "openrouter_api_key", SecretStr("fake"))
    monkeypatch.setattr(main.cfg, "ai_daily_limit", 1)
    monkeypatch.setattr(main.cfg, "ai_rate_limit", 5)
    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    data = {"question":"Kia Rio", "history":[{"question":"Масло", "answer":"Какая машина?"}]}
    assert client.post("/api/chat", json=data).json()["service"] == "oil"
    assert client.post("/api/chat", json=data).status_code == 429
