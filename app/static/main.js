const $ = selector => document.querySelector(selector);
const order = $('#order'), modal = $('#booking'), chat = $('#chat'), toggle = $('#toggle');
const historyItems = [];
let draft = {};

function menu(open) {
  $('#nav').classList.toggle('open', open);
  $('#menu').setAttribute('aria-expanded', String(open));
}
$('#menu').onclick = () => menu(!$('#nav').classList.contains('open'));
$('#nav').onclick = () => menu(false);

function showChat(open) {
  chat.hidden = !open;
  menu(false);
  toggle.setAttribute('aria-expanded', String(open));
  if(open) $('#ask input')?.focus();
  else toggle.focus({preventScroll:true});
}
toggle.onclick = () => showChat(chat.hidden);
$('aside .close').onclick = () => showChat(false);
$('#log a')?.addEventListener('click', () => showChat(false));
document.addEventListener('keydown', e => {
  if(e.key === 'Escape') {
    menu(false);
    if(!chat.hidden) showChat(false);
  }
});

function booking(values) {
  menu(false);
  if(!chat.hidden) showChat(false);
  order.reset();
  order.hidden = false;
  $('#saved').hidden = true;
  $('output').textContent = '';
  for(const key of ['service','car','day']) {
    order.elements[key].value = values[key] || '';
  }
  modal.showModal();
}
document.querySelectorAll('[data-book]').forEach(el => {
  el.onclick = () => booking({service:el.dataset.book});
});
$('#transfer').onclick = () => booking(draft);
$('dialog .close').onclick = () => modal.close();

async function post(path, body) {
  let response;
  try {
    response = await fetch('/api/'+path, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
    });
  } catch {
    throw new Error('Нет связи с сервером. Проверьте подключение.');
  }
  const data = await response.json().catch(() => null);
  if(!response.ok || !data) throw new Error(data?.detail || 'Сервис временно недоступен.');
  return data;
}

order.onsubmit = async e => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(order));
  data.phone = data.phone.replace(/[()\s-]/g,'');
  if(!/^(\+7|8)\d{10}$/.test(data.phone)){
    $('output').textContent = 'Введите телефон в формате +7 (000) 000-00-00';
    return;
  }
  $('#order button').disabled = true;
  try {
    await post('bookings', data);
    order.hidden = true;
    $('#saved').hidden = false;
    order.reset();
  } catch(err) {
    $('output').textContent = err.message;
  } finally {
    $('#order button').disabled = false;
  }
};

function bubble(text, mine=false) {
  const el = document.createElement('div');
  el.textContent = text;
  if(mine) el.className = 'mine';
  $('#log').append(el);
  $('#log').scrollTop = $('#log').scrollHeight;
  return el;
}

const ask = $('#ask');
if(ask) {
  document.querySelectorAll('#quick button').forEach(btn => {
    btn.onclick = () => {
      $('#ask input').value = btn.textContent;
      ask.requestSubmit();
    };
  });
  ask.onsubmit = async e => {
    e.preventDefault();
    const input = $('#ask input'), question = input.value.trim();
    if(!question || input.disabled) return;
    $('#quick')?.remove();
    bubble(question,true);
    input.value = '';
    input.disabled = $('#ask button').disabled = true;
    const pending = bubble('Печатает…');
    try {
      const data = await post('chat',{question, history:historyItems});
      historyItems.push({question,answer:data.reply});
      if(historyItems.length > 5) historyItems.shift();
      draft = data;
      pending.textContent = data.reply;
    } catch(err) {
      pending.textContent = err.message;
    } finally {
      input.disabled = $('#ask button').disabled = false;
      $('#log').scrollTop = $('#log').scrollHeight;
      if(!chat.hidden) input.focus();
    }
  };
}

const filters = $('.filters');
if (filters) {
  filters.hidden = false;
  filters.onclick = event => {
    const selected = event.target.closest('[data-filter]');
    if (!selected) return;
    const group = selected.dataset.filter;
    filters.querySelectorAll('button').forEach(button => {
      button.setAttribute('aria-pressed', String(button === selected));
    });
    document.querySelectorAll('[data-group]').forEach(row => {
      row.hidden = Boolean(group && row.dataset.group !== group);
    });
  };
}



// The image contours, pins and part labels share the same service IDs.
const hero = $('.hero');
if (hero) {
  const switches = hero.querySelectorAll('button[data-part]');
  const highlights = hero.querySelectorAll('[data-highlight]');
  const offers = hero.querySelectorAll('.offer');

  let hoverTimer;
  function selectPart(control) {
    clearTimeout(hoverTimer);
    if (!control) return;
    const id = control.dataset.part;
    hero.querySelector('.intro [data-book]').dataset.book = id;
    if (hero.dataset.active === id) return;
    hero.dataset.active = id;
    switches.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.part === id)));
    highlights.forEach(layer => layer.toggleAttribute('data-visible', layer.dataset.highlight === id));
    offers.forEach(offer => offer.hidden = offer.dataset.book !== id);
  }

  // The contour and its pin form one continuous hover area.
  hero.addEventListener('pointerover', event => {
    if (event.pointerType === 'touch') return;
    const control = event.target.closest('[data-part]');
    if (!control) return;
    if (event.relatedTarget?.closest?.('[data-part]')?.dataset.part === control.dataset.part) return;
    clearTimeout(hoverTimer);
    if (control.closest('.parts') || control.dataset.part === hero.dataset.active) {
      selectPart(control);
      return;
    }
    // Ignore brief crossings of another part on the way to the price.
    hoverTimer = setTimeout(() => selectPart(control), 65);
  });
  hero.addEventListener('pointerout', event => {
    const from = event.target.closest('[data-part]');
    const to = event.relatedTarget?.closest?.('[data-part]');
    if (from && from.dataset.part !== to?.dataset.part) clearTimeout(hoverTimer);
  });
  hero.addEventListener('click', event => selectPart(event.target.closest('[data-part]')));
  hero.addEventListener('focusin', event => selectPart(event.target.closest('[data-part]')));
  hero.addEventListener('keydown', event => {
    if (event.key === 'Enter' && event.target.matches('button[data-part]')) {
      event.preventDefault();
      hero.querySelector('.offer:not([hidden])').focus();
    }
  });
}

const gallery = $('.gallery');
if (gallery) {
  const frames = [...document.querySelectorAll('.frames img')];
  const steps = [...gallery.querySelectorAll('.steps button')];
  let active = 0;
  function moveTo(index) {
    active = (index + frames.length) % frames.length;
    frames.forEach((frame, i) => {
      frame.setAttribute('aria-hidden', String(i !== active));
      steps[i].setAttribute('aria-pressed', String(i === active));
    });
  }
  gallery.hidden = false;
  $('.prev').onclick = () => moveTo(active - 1);
  $('.next').onclick = () => moveTo(active + 1);
  steps.forEach((step, i) => step.onclick = () => moveTo(i));
  gallery.onkeydown = e => {
    if (e.key === 'ArrowLeft') moveTo(active - 1);
    if (e.key === 'ArrowRight') moveTo(active + 1);
  };
  let start;
  $('.photos').addEventListener('touchstart', e => start = e.touches[0], {passive:true});
  $('.photos').addEventListener('touchend', e => {
    if (!start) return;
    const dx = e.changedTouches[0].clientX - start.clientX;
    const dy = e.changedTouches[0].clientY - start.clientY;
    if (Math.abs(dx) > Math.max(50, Math.abs(dy)*1.5)) moveTo(active - Math.sign(dx));
    start = null;
  });
}
const header = $('header');
function updateHeader() {
  header.classList.toggle('scrolled', window.scrollY > 0);
}
window.addEventListener('scroll', updateHeader, {passive:true});
updateHeader();
