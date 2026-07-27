/* Łowca Cen - PWA front-end. Vanilla JS, no frameworks, no localStorage:
   every piece of state comes from the API. */

const state = {
  products: [],
  alerts: [],
  shops: [],
  status: null,
  historyDays: 30,
  currentProduct: null,
};

const SERIES_COLORS = ['#fb923c', '#38bdf8', '#a78bfa', '#34d399', '#f472b6', '#facc15'];

/* ------------------------------------------------------------------ utils */
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function money(value) {
  if (value === null || value === undefined) return '—';
  return new Intl.NumberFormat('pl-PL', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    .format(value) + ' zł';
}

function when(iso) {
  if (!iso) return 'brak danych';
  const date = new Date(iso);
  const diffMin = Math.round((Date.now() - date.getTime()) / 60000);
  if (diffMin < 1) return 'przed chwilą';
  if (diffMin < 60) return `${diffMin} min temu`;
  if (diffMin < 60 * 24) return `${Math.round(diffMin / 60)} godz. temu`;
  return date.toLocaleString('pl-PL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function trendMarkup(trend) {
  if (!trend || trend.kierunek === 'brak') {
    return '<span class="trend brak" title="Za mało danych z 7 dni">– brak trendu 7 dni</span>';
  }
  if (trend.kierunek === 'flat') return '<span class="trend flat">→ bez zmian (7 dni)</span>';
  const arrow = trend.kierunek === 'down' ? '▼' : '▲';
  const sign = trend.procent > 0 ? '+' : '';
  return `<span class="trend ${trend.kierunek}">${arrow} ${sign}${trend.procent}% (7 dni)</span>`;
}

function escapeHtml(text) {
  return String(text ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

let toastTimer = null;
function toast(message) {
  const el = $('#toast');
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3500);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    cache: 'no-store',
    ...options,
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    throw new Error((data && (data.detail || data.status)) || `HTTP ${response.status}`);
  }
  return data;
}

/* ------------------------------------------------------------ navigation */
function showView(name) {
  $$('.view').forEach((v) => v.classList.remove('active'));
  const view = $(`#view-${name}`);
  if (view) view.classList.add('active');
  $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.view === name));
  window.scrollTo({ top: 0 });
}

/* --------------------------------------------------------- (a) products */
function renderProducts() {
  const box = $('#products');
  if (!state.products.length) {
    box.innerHTML = '<p class="empty">Brak produktów. Dodaj pierwszy w zakładce „Dodaj”.</p>';
    return;
  }

  box.innerHTML = state.products.map((product) => {
    const shops = product.sklepy.map((shop) => `
      <div class="shop-row">
        <span class="shop-name">
          <a href="${escapeHtml(shop.url)}" target="_blank" rel="noopener">${escapeHtml(shop.nazwa_sklepu)}</a>
          ${shop.najnizsza ? '<span class="badge">najniższa</span>' : ''}
        </span>
        <span class="shop-price ${shop.najnizsza ? 'best' : ''}">
          ${money(shop.cena)}
          ${trendMarkup(shop.trend)}
        </span>
      </div>`).join('');

    const extras = [];
    if (product.prog_ceny) extras.push(`próg: ${money(product.prog_ceny)}`);
    if (product.ceneo_min) extras.push(`Ceneo min: ${money(product.ceneo_min)}`);
    const updated = product.sklepy.map((s) => s.timestamp).filter(Boolean).sort().pop();
    if (updated) extras.push(`aktualizacja: ${when(updated)}`);

    return `
      <article class="card ${product.ponizej_progu ? 'deal' : ''}" data-product="${escapeHtml(product.nazwa)}">
        <h3>${escapeHtml(product.nazwa)}</h3>
        <div class="headline">
          <span class="price-big">${money(product.najnizsza_cena)}</span>
          ${trendMarkup(product.trend)}
          ${product.ponizej_progu ? '<span class="badge orange">poniżej progu</span>' : ''}
        </div>
        ${shops}
        <p class="meta">${escapeHtml(extras.join(' · '))}</p>
        <div class="row-actions">
          <button class="secondary" data-action="history" data-product="${escapeHtml(product.nazwa)}">Historia</button>
          <button class="secondary" data-action="edit" data-product="${escapeHtml(product.nazwa)}">Edytuj</button>
          <button class="danger" data-action="delete" data-product="${escapeHtml(product.nazwa)}">Usuń</button>
        </div>
      </article>`;
  }).join('');
}

/* ---------------------------------------------------------- (c) alerts */
function renderAlerts() {
  const box = $('#alerts');
  if (!state.alerts.length) {
    box.innerHTML = '<p class="empty">Brak alertów. Gdy cena spadnie, pojawi się tutaj.</p>';
    return;
  }
  box.innerHTML = state.alerts.map((alert) => `
    <article class="card deal">
      <h3>🔥 ${escapeHtml(alert.product)}</h3>
      <div class="headline">
        <span class="price-big">${money(alert.price)}</span>
        <span class="badge grey">${escapeHtml(alert.nazwa_sklepu || alert.shop)}</span>
        ${alert.previous_price ? `<span class="trend down">było ${money(alert.previous_price)}</span>` : ''}
      </div>
      <p class="meta">Powód: ${escapeHtml(alert.reason)}</p>
      <p class="meta">${when(alert.timestamp)}</p>
      ${alert.url ? `<div class="row-actions"><a class="secondary" style="padding:10px 14px;border-radius:10px;text-decoration:none;border:1px solid var(--line);background:var(--bg-soft);color:var(--text)" href="${escapeHtml(alert.url)}" target="_blank" rel="noopener">Otwórz ofertę</a></div>` : ''}
    </article>`).join('');
}

/* ------------------------------------------------- (b) history + chart */
function buildChart(series) {
  const width = 340;
  const height = 200;
  const pad = { left: 46, right: 10, top: 12, bottom: 24 };

  const points = series.flatMap((s) => s.punkty);
  if (!points.length) return '<p class="empty">Brak pomiarów w tym okresie.</p>';

  const times = points.map((p) => new Date(p.timestamp).getTime());
  const prices = points.map((p) => p.cena);
  const tMin = Math.min(...times);
  const tMax = Math.max(...times);
  const pMin = Math.min(...prices);
  const pMax = Math.max(...prices);
  const spanT = tMax - tMin || 1;
  const spanP = (pMax - pMin) || Math.max(1, pMax * 0.05);
  const lowP = pMin - spanP * 0.1;
  const highP = pMax + spanP * 0.1;

  const x = (t) => pad.left + ((t - tMin) / spanT) * (width - pad.left - pad.right);
  const y = (p) => pad.top + (1 - (p - lowP) / (highP - lowP)) * (height - pad.top - pad.bottom);

  const gridLines = [0, 0.5, 1].map((frac) => {
    const price = lowP + frac * (highP - lowP);
    const yy = y(price);
    return `<line x1="${pad.left}" y1="${yy}" x2="${width - pad.right}" y2="${yy}"
              stroke="#2a3852" stroke-width="1"/>
            <text x="4" y="${yy + 4}" fill="#94a3b8" font-size="9">${Math.round(price)}</text>`;
  }).join('');

  const paths = series.map((s, index) => {
    const color = SERIES_COLORS[index % SERIES_COLORS.length];
    const sorted = [...s.punkty].sort((a, b) => new Date(a.timestamp) - new Date(b.timestamp));
    const d = sorted.map((p, i) => `${i ? 'L' : 'M'}${x(new Date(p.timestamp).getTime()).toFixed(1)},${y(p.cena).toFixed(1)}`).join(' ');
    const dots = sorted.length <= 40
      ? sorted.map((p) => `<circle cx="${x(new Date(p.timestamp).getTime()).toFixed(1)}" cy="${y(p.cena).toFixed(1)}" r="2" fill="${color}"><title>${escapeHtml(s.nazwa_sklepu)}: ${money(p.cena)} (${when(p.timestamp)})</title></circle>`).join('')
      : '';
    return `<path d="${d}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/>${dots}`;
  }).join('');

  const startLabel = new Date(tMin).toLocaleDateString('pl-PL', { day: '2-digit', month: '2-digit' });
  const endLabel = new Date(tMax).toLocaleDateString('pl-PL', { day: '2-digit', month: '2-digit' });

  return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Wykres historii cen">
    ${gridLines}
    ${paths}
    <text x="${pad.left}" y="${height - 6}" fill="#94a3b8" font-size="9">${startLabel}</text>
    <text x="${width - pad.right}" y="${height - 6}" fill="#94a3b8" font-size="9" text-anchor="end">${endLabel}</text>
  </svg>`;
}

async function openHistory(name) {
  state.currentProduct = name;
  showView('historia');
  $('#historia-tytul').textContent = name;
  $('#chart-wrap').innerHTML = '<p class="empty">Ładowanie…</p>';
  $('#chart-legend').innerHTML = '';
  $('#historia-akcje').innerHTML = `
    <button class="secondary" data-action="edit" data-product="${escapeHtml(name)}">Edytuj produkt</button>`;

  try {
    const data = await api(`/api/history/${encodeURIComponent(name)}?dni=${state.historyDays}`);
    $('#chart-wrap').innerHTML = buildChart(data.serie);
    $('#chart-legend').innerHTML = data.serie.map((s, index) => {
      const last = s.punkty[s.punkty.length - 1];
      return `<span><span class="dot" style="background:${SERIES_COLORS[index % SERIES_COLORS.length]}"></span>
        ${escapeHtml(s.nazwa_sklepu)} — ${money(last ? last.cena : null)}</span>`;
    }).join('');
  } catch (error) {
    $('#chart-wrap').innerHTML = `<p class="empty">Błąd: ${escapeHtml(error.message)}</p>`;
  }
}

/* --------------------------------------------------- (d) product form */
function renderShopInputs(product) {
  $('#shop-inputs').innerHTML = state.shops.map((shop) => {
    const value = product && product.sklepy
      ? (product.sklepy.find((s) => s.sklep === shop.klucz) || {}).url || ''
      : '';
    return `<label>${escapeHtml(shop.nazwa)} — URL produktu
      <input type="url" data-shop="${escapeHtml(shop.klucz)}" value="${escapeHtml(value)}"
             placeholder="https://${escapeHtml(shop.domeny[0])}/…">
    </label>`;
  }).join('');
}

function fillForm(product) {
  $('#form-tytul').textContent = product ? `Edycja: ${product.nazwa}` : 'Nowy produkt';
  $('#oryginalna-nazwa').value = product ? product.nazwa : '';
  $('#f-nazwa').value = product ? product.nazwa : '';
  $('#f-prog').value = product && product.prog_ceny ? product.prog_ceny : '';
  $('#f-ceneo').value = product && product.url_ceneo ? product.url_ceneo : '';
  renderShopInputs(product);
  $('#form-msg').textContent = '';
  $('#form-msg').className = 'msg';
}

async function submitForm(event) {
  event.preventDefault();
  const msg = $('#form-msg');
  const urls = {};
  $$('#shop-inputs input').forEach((input) => {
    if (input.value.trim()) urls[input.dataset.shop] = input.value.trim();
  });
  const payload = {
    nazwa: $('#f-nazwa').value.trim(),
    prog_ceny: $('#f-prog').value ? Number($('#f-prog').value) : null,
    url_ceneo: $('#f-ceneo').value.trim() || null,
    urls,
  };
  const original = $('#oryginalna-nazwa').value;

  try {
    if (original) {
      await api(`/api/products/${encodeURIComponent(original)}`, { method: 'PUT', body: JSON.stringify(payload) });
    } else {
      await api('/api/products', { method: 'POST', body: JSON.stringify(payload) });
    }
    msg.textContent = 'Zapisano.';
    msg.className = 'msg ok';
    fillForm(null);
    await loadProducts();
    showView('produkty');
    toast('Produkt zapisany');
  } catch (error) {
    msg.textContent = `Błąd: ${error.message}`;
    msg.className = 'msg err';
  }
}

async function deleteProduct(name) {
  if (!window.confirm(`Usunąć „${name}” z monitorowania?\n(Historia cen zostanie zachowana.)`)) return;
  try {
    await api(`/api/products/${encodeURIComponent(name)}`, { method: 'DELETE' });
    await loadProducts();
    toast('Produkt usunięty');
  } catch (error) {
    toast(`Błąd: ${error.message}`);
  }
}

/* ------------------------------------------------------- (e) push setup */
function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = window.atob(base64);
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
}

async function enablePush() {
  const msg = $('#push-msg');
  msg.className = 'msg';
  try {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
      throw new Error('Ta przeglądarka nie obsługuje Web Push. Na iPhonie dodaj aplikację do ekranu początkowego (iOS 16.4+).');
    }
    const { public_key: publicKey } = await api('/api/push/key');
    if (!publicKey) throw new Error('Brak kluczy VAPID — wygeneruj je: python tools/generate_vapid.py');

    const permission = await Notification.requestPermission();
    if (permission !== 'granted') throw new Error('Nie udzielono zgody na powiadomienia.');

    const registration = await navigator.serviceWorker.ready;
    const existing = await registration.pushManager.getSubscription();
    const subscription = existing || await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(publicKey),
    });
    await api('/api/push/subscribe', { method: 'POST', body: JSON.stringify(subscription.toJSON()) });
    msg.textContent = 'Powiadomienia włączone na tym urządzeniu.';
    msg.className = 'msg ok';
  } catch (error) {
    msg.textContent = `Błąd: ${error.message}`;
    msg.className = 'msg err';
  }
}

/* ------------------------------------------------------------- loading */
async function loadProducts() {
  state.products = await api('/api/products');
  renderProducts();
}

async function loadAlerts() {
  state.alerts = await api('/api/alerts?limit=50');
  renderAlerts();
}

async function loadStatus() {
  state.status = await api('/api/status');
  const s = state.status;
  const next = s.nastepny_przebieg ? new Date(s.nastepny_przebieg).toLocaleTimeString('pl-PL',
    { hour: '2-digit', minute: '2-digit' }) : '—';
  const last = s.ostatni_przebieg || {};
  $('#status-line').textContent =
    `Co ${s.interwal_minut} min · następny: ${next}` +
    (last.finished ? ` · ostatni: ${when(last.finished)}` : '') +
    (s.przebieg_w_toku ? ' · trwa sprawdzanie…' : '');

  $('#status-box').innerHTML = `
    <p>Interwał: <strong>${s.interwal_minut} min</strong></p>
    <p>Próg spadku: <strong>${s.prog_spadku_procent}%</strong> · próg Ceneo: <strong>${s.prog_ceneo_procent}%</strong></p>
    <p>Web Push: <strong>${s.vapid_public_key ? 'skonfigurowany' : 'brak kluczy VAPID'}</strong></p>
    <p>ntfy: <strong>${s.ntfy_topic ? escapeHtml(s.ntfy_topic) : 'wyłączone'}</strong></p>
    <p>Pomiary: <strong>${s.statystyki.pomiary}</strong> · alerty: <strong>${s.statystyki.alerty}</strong>
       · subskrypcje push: <strong>${s.statystyki.subskrypcje}</strong></p>
    ${last.bledy && last.bledy.length ? `<p>Błędy ostatniego przebiegu: ${escapeHtml(last.bledy.map((e) => `${e.sklep}/${e.produkt}: ${e.blad}`).join(' | '))}</p>` : ''}`;
}

async function refreshAll() {
  await Promise.all([loadProducts(), loadAlerts(), loadStatus()]);
}

async function forceCheck() {
  const button = $('#btn-refresh');
  button.classList.add('spin');
  toast('Sprawdzam ceny… to potrwa kilkadziesiąt sekund');
  try {
    const result = await api('/api/check', { method: 'POST' });
    const prices = (result.pomiary || []).length;
    const alerts = (result.alerty || []).length;
    const errors = (result.bledy || []).length;
    toast(`Gotowe: ${prices} cen, ${alerts} alertów, ${errors} błędów`);
  } catch (error) {
    toast(`Błąd: ${error.message}`);
  } finally {
    button.classList.remove('spin');
    await refreshAll();
  }
}

/* --------------------------------------------------------------- events */
function bindEvents() {
  $$('.tab').forEach((tab) => tab.addEventListener('click', () => {
    showView(tab.dataset.view);
    if (tab.dataset.view === 'alerty') loadAlerts();
    if (tab.dataset.view === 'ustawienia') loadStatus();
    if (tab.dataset.view === 'dodaj' && !$('#oryginalna-nazwa').value) fillForm(null);
  }));

  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-action]');
    if (!button) return;
    const name = button.dataset.product;
    if (button.dataset.action === 'history') openHistory(name);
    if (button.dataset.action === 'delete') deleteProduct(name);
    if (button.dataset.action === 'edit') {
      fillForm(state.products.find((p) => p.nazwa === name));
      showView('dodaj');
    }
  });

  $('#btn-back').addEventListener('click', () => showView('produkty'));
  $('#btn-refresh').addEventListener('click', forceCheck);
  $('#product-form').addEventListener('submit', submitForm);
  $('#btn-form-reset').addEventListener('click', () => fillForm(null));
  $('#btn-push').addEventListener('click', enablePush);
  $('#btn-test').addEventListener('click', async () => {
    try {
      const result = await api('/api/notify/test', { method: 'POST' });
      $('#push-msg').textContent =
        `Web Push: ${result.web_push} · macOS: ${result.macos} · ntfy: ${result.ntfy}`;
      $('#push-msg').className = 'msg ok';
    } catch (error) {
      $('#push-msg').textContent = `Błąd: ${error.message}`;
      $('#push-msg').className = 'msg err';
    }
  });

  $$('.range-picker .chip').forEach((chip) => chip.addEventListener('click', () => {
    $$('.range-picker .chip').forEach((c) => c.classList.remove('active'));
    chip.classList.add('active');
    state.historyDays = Number(chip.dataset.dni);
    if (state.currentProduct) openHistory(state.currentProduct);
  }));

  // Refresh when the PWA returns to the foreground (data always from network).
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') refreshAll().catch(() => {});
  });
}

/* ----------------------------------------------------------------- init */
async function init() {
  bindEvents();
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/service-worker.js').catch((error) => {
      console.warn('Service worker registration failed', error);
    });
  }
  try {
    state.shops = await api('/api/shops');
    renderShopInputs(null);
    await refreshAll();
  } catch (error) {
    toast(`Błąd połączenia: ${error.message}`);
  }
  setInterval(() => loadStatus().catch(() => {}), 60000);
}

init();
