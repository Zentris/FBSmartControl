'use strict';
const $ = (id) => document.getElementById(id);
const store = {
  get(k, d) { try { const v = localStorage.getItem('fbsmart.' + k); return v === null ? d : v; } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem('fbsmart.' + k, v); } catch (e) { /* ignorieren */ } },
};

/* ---- kleine Helfer: DOM ohne innerHTML (alle Werte kommen als Text) ---- */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null) el.append(c);
  return el;
}
async function api(path, opts) {
  const o = Object.assign({ credentials: 'same-origin', headers: {} }, opts || {});
  if (o.body !== undefined) { o.method = 'POST'; o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(o.body); }
  o.headers['X-Requested-With'] = 'fbsmart';
  const r = await fetch(path, o);
  if (r.status === 401) { location.href = '/login'; throw new Error('Nicht angemeldet'); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}
const dot = (cls) => h('span', { class: 'dot ' + (cls || '') });

/* ---- Design und Skalierung ---- */
const SCALES = [70, 80, 90, 100, 110, 125, 140, 160, 180, 200, 240, 280, 320];
let scale = parseFloat(store.get('scale', '125')) || 125;
function applyScale() { document.documentElement.style.fontSize = scale + '%'; $('scale').textContent = Math.round(scale) + ' %'; store.set('scale', scale); }
$('bigger').onclick = () => { scale = SCALES.find((s) => s > scale + 0.5) || SCALES[SCALES.length - 1]; applyScale(); };
$('smaller').onclick = () => { scale = [...SCALES].reverse().find((s) => s < scale - 0.5) || SCALES[0]; applyScale(); };
$('scale').onclick = () => { scale = 125; applyScale(); };
applyScale();
$('theme').value = store.get('theme', 'light');
$('theme').onchange = () => { document.documentElement.dataset.theme = $('theme').value; store.set('theme', $('theme').value); };

/* ---- Seiten ---- */
let page = store.get('page', 'devices');
function showPage(p) {
  page = p; store.set('page', p);
  for (const name of ['devices', 'watch', 'settings']) {
    $('page-' + name).hidden = name !== p;
    $('tab-' + name).classList.toggle('active', name === p);
  }
  if (p === 'watch') loadWatch(); else if (p === 'settings') loadSettings(); else loadDevices(false);
}
document.querySelectorAll('.tab[data-page]').forEach((b) => (b.onclick = () => showPage(b.dataset.page)));

/* ---- Geräte ---- */
let devices = [], selected = store.get('selected', ''), view = 'data', detail = null, devError = null;
$('auto').checked = store.get('auto', '1') === '1';
$('auto-secs').value = store.get('auto-secs', '30');
$('auto').onchange = () => store.set('auto', $('auto').checked ? '1' : '0');
$('auto-secs').onchange = () => store.set('auto-secs', $('auto-secs').value);
$('filter').oninput = renderList;
$('only-problems').onchange = renderList;
$('reload').onclick = () => loadDevices(true);

let lastLoad = 0;
async function loadDevices(force) {
  lastLoad = Date.now();
  $('spin').hidden = false;
  try {
    const j = await api('/api/devices' + (force ? '?refresh=1' : ''));
    devices = j.devices; devError = j.error;
    if (j.updated) $('updated').textContent = 'Aktualisiert: ' + j.updated;
    renderList();
    if (selected) await loadDetail(selected, false);
  } catch (e) { devError = e.message; }
  $('spin').hidden = true;
  renderStatus();
}
function renderList() {
  const f = $('filter').value.trim().toLowerCase(), only = $('only-problems').checked;
  $('problem-count').textContent = devices.filter((d) => d.health !== 'ok').length;
  const box = $('list'); box.replaceChildren();
  const shown = devices.filter((d) => (!only || d.health !== 'ok') &&
    (!f || [d.name, d.product, d.ain].some((x) => x.toLowerCase().includes(f))));
  if (!shown.length) box.append(h('p', { class: 'muted', text: devices.length ? 'Kein Gerät passt zum Filter.' : 'Keine Geräte geladen.' }));
  for (const d of shown) {
    let info = d.summary || d.product;
    if (!d.present) info = 'nicht verbunden' + (d.summary ? ' · ' + d.summary : '');
    if (d.watched) info += ' · überwacht';
    box.append(h('button', { class: 'item' + (d.ain === selected ? ' sel' : ''), role: 'option', onclick: () => select(d.ain) },
      dot(d.health), h('span', { class: 'name', text: d.name }), h('span', { class: 'info', text: info })));
  }
}
function select(ain) { selected = ain; store.set('selected', ain); renderList(); loadDetail(ain, true); }
async function loadDetail(ain, reset) {
  if (reset) detail = null;
  try { detail = await api('/api/device?ain=' + encodeURIComponent(ain)); } catch (e) { detail = null; }
  renderDetail();
}
function renderDetail() {
  const box = $('detail'); box.replaceChildren();
  if (!detail) { box.append(h('p', { class: 'muted center', text: selected ? 'Das Gerät ist nicht mehr vorhanden.' : 'Gerät in der Liste auswählen, um die Daten anzuzeigen.' })); return; }
  box.append(
    h('div', { class: 'dhead' }, h('h2', { text: detail.name }), dot(detail.present ? 'ok' : 'bad'),
      h('span', { class: 'badge ' + (detail.present ? 'ok-t' : 'bad-t'), text: detail.present ? 'verbunden' : 'NICHT VERBUNDEN' })),
    h('p', { class: 'muted', text: detail.product + ' · AIN ' + detail.ain }),
    h('div', { class: 'subtabs' },
      h('button', { class: 'tab' + (view === 'data' ? ' active' : ''), text: 'Daten', onclick: () => { view = 'data'; renderDetail(); } }),
      h('button', { class: 'tab' + (view === 'xml' ? ' active' : ''), text: 'XML', onclick: () => { view = 'xml'; renderDetail(); } }),
      view === 'xml' ? h('button', { text: 'Kopieren', onclick: () => navigator.clipboard && navigator.clipboard.writeText(detail.raw) }) : null),
    ...(view === 'xml' ? [h('pre', { class: 'xml', text: detail.raw })] : detail.sections.map((s) =>
      h('details', { open: '' }, h('summary', { text: s.name }),
        h('table', { class: 'kv' }, s.rows.map((r) => h('tr', {}, h('td', { text: r[0] }), h('td', { class: r[2] ? r[2] + '-t' : '', text: r[1] }))))))));
}

/* ---- Überwachung ---- */
let wdata = null, wform = null, wsaved = null, wdirty = false;
function cfgKey(c) { return JSON.stringify([c.interval, c.confirm, [...c.devices].sort()]); }
async function loadWatch() {
  try { wdata = await api('/api/watch'); } catch (e) { return; }
  if (!wform || !wdirty) { wform = JSON.parse(JSON.stringify(wdata.config)); wsaved = cfgKey(wdata.config); }
  renderWatch(); renderStatus();
}
function fmtInterval(s) { return s % 60 === 0 ? '= ' + (s / 60) + ' min' : s >= 60 ? '= ' + Math.floor(s / 60) + ' min ' + (s % 60) + ' s' : ''; }
function updateDirty() {
  wdirty = cfgKey(wform) !== wsaved;
  $('w-save').disabled = !wdirty; $('w-discard').disabled = !wdirty;
  $('w-interval-h').textContent = fmtInterval(wform.interval);
  $('w-msg').textContent = wdirty ? 'ungespeicherte Änderungen' : '';
}
function renderWatch() {
  const d = wdata, norm = (a) => a.replace(/\s+/g, '');
  $('w-interval').value = wform.interval; $('w-confirm').value = wform.confirm;
  const box = $('w-devices'); box.replaceChildren();
  if (!d.known.length) box.append(h('p', { class: 'muted', text: 'Keine Geräte bekannt (FRITZ!Box nicht abrufbar?).' }));
  for (const k of d.known) {
    const cb = h('input', { type: 'checkbox' });
    cb.checked = wform.devices.some((a) => norm(a) === norm(k.ain));
    cb.onchange = () => {
      wform.devices = wform.devices.filter((a) => norm(a) !== norm(k.ain));
      if (cb.checked) wform.devices.push(k.ain);
      updateDirty();
    };
    box.append(h('label', { class: 'check' }, cb, k.label));
  }
  updateDirty();


  const st = $('svc-state'); st.replaceChildren();
  if (d.alive) st.append(dot('ok'), h('span', { class: 'ok-t', text: 'Dienst läuft' }),
    h('span', { class: 'muted small', text: d.config.devices.length ? 'Letzte Prüfung ' + (d.last_check || '–') : 'keine Geräte ausgewählt' }));
  else st.append(dot('bad'), h('span', { class: 'bad-t', text: 'Dienst antwortet nicht' }));

  const s = $('w-state'); s.replaceChildren();
  if (d.box.status === 'down') s.append(h('p', { class: 'bad-t', text: 'FRITZ!Box nicht erreichbar seit ' + d.box.since }));
  if (d.box.status === 'auth') s.append(h('p', { class: 'bad-t', text: 'Anmeldung an der FRITZ!Box abgelehnt seit ' + d.box.since }));
  if (!d.devices.length) s.append(h('p', { class: 'muted', text: 'Keine Geräte überwacht.' }));
  else s.append(h('table', { class: 'state' }, d.devices.map((v) => {
    const t = { ok: ['verbunden', 'ok'], lost: ['KONTAKT VERLOREN', 'bad'], missing: ['NICHT MEHR IN DER FRITZ!BOX', 'bad'], unknown: ['unbekannt', ''] }[v.state];
    return h('tr', {}, h('td', {}, dot(t[1])), h('td', { text: v.name || v.ain }),
      h('td', { class: t[1] ? t[1] + '-t' : 'muted', text: t[0] }),
      h('td', { class: 'muted', text: v.since ? 'seit ' + v.since_text + ' (' + v.duration + ')' : '' }));
  })));

  const only = $('w-only-warn').checked, ev = $('w-events'); ev.replaceChildren();
  $('w-count').textContent = '(' + d.events.length + ' gespeichert)';
  const shown = d.events.filter((e) => !only || e.level === 'WARN' || e.level === 'ERROR');
  if (!shown.length) ev.append(h('p', { class: 'muted', text: 'Noch keine Ereignisse.' }));
  for (const e of shown) ev.append(h('div', { class: 'ev ' + e.level }, h('span', { class: 'ts', text: e.ts }), h('span', { class: 'lv', text: e.level }), h('span', { class: 'msg', text: e.msg })));
}
/* ---- Einstellungen: Benachrichtigung ---- */
const PRIO = { 1: 'minimal', 2: 'niedrig', 3: 'normal', 4: 'hoch', 5: 'dringend' };
let sform = null, ssaved = '', sdata = null;
for (const id of ['s-prio-alert', 's-prio-ok']) for (const [k, v] of Object.entries(PRIO)) $(id).append(h('option', { value: k, text: k + ' – ' + v }));
const sDirty = () => !!sform && JSON.stringify(sform) !== ssaved;
function sButtons() {
  const d = sDirty();
  $('s-save').disabled = !d; $('s-discard').disabled = !d;
  $('s-test').disabled = d || !sdata || !(sdata.config.ntfy.length + sdata.config.whatsapp.length);
}
function toForm(c) {
  return { prio_alert: c.prio_alert, prio_ok: c.prio_ok, whatsapp_alerts_only: !!c.whatsapp_alerts_only,
    ntfy: c.ntfy.map((a) => Object.assign({}, a, { password: '', token: '' })),
    whatsapp: c.whatsapp.map((w) => Object.assign({}, w, { apikey: '' })) };
}
function inp(obj, key, o) {
  o = o || {};
  const el = h('input', { type: o.type || 'text', placeholder: o.placeholder || '', autocomplete: 'off', spellcheck: 'false' });
  el.value = obj[key] || '';
  el.oninput = () => { obj[key] = el.value; sButtons(); };
  return el;
}
function sel(obj, key, options) {
  const el = h('select', {}, options.map(([v, t]) => h('option', { value: v, text: t })));
  el.value = obj[key];
  el.onchange = () => { obj[key] = el.value; renderSettings(); };
  return el;
}
const fld = (label, el) => h('label', { class: 'f' }, h('span', { text: label }), el);
function stLine(a) { return h('div', { class: 'small muted', id: a.id ? 'st-' + a.id : null, text: a.id ? '' : 'noch nicht gespeichert' }); }
function card(title, obj, list, fields) {
  return h('div', { class: 'acc' },
    h('div', { class: 'row between' }, h('strong', { text: title }),
      h('button', { class: 'flat', text: 'Entfernen', onclick: () => { list.splice(list.indexOf(obj), 1); renderSettings(); } })),
    h('div', { class: 'grid' }, fields), stLine(obj));
}
function renderSettings() {
  $('s-prio-alert').value = sform.prio_alert; $('s-prio-ok').value = sform.prio_ok; $('s-wa-only').checked = sform.whatsapp_alerts_only;
  const nt = $('s-ntfy'); nt.replaceChildren();
  if (!sform.ntfy.length) nt.append(h('p', { class: 'muted', text: 'Keine ntfy-Konten.' }));
  sform.ntfy.forEach((a, i) => {
    const f = [fld('Name', inp(a, 'name', { placeholder: 'ntfy-' + (i + 1) })),
      fld('Server-URL', inp(a, 'url', { placeholder: 'http://192.168.178.20:8080' })),
      fld('Topic (Groß-/Kleinschreibung beachten)', inp(a, 'topic')),
      fld('Zusätzliche Tags (mit Komma trennen, z. B. house, heizung)', inp(a, 'tags')),
      fld('Anmeldung', sel(a, 'auth', [['none', 'ohne'], ['basic', 'Benutzer/Passwort'], ['token', 'Token']]))];
    if (a.auth === 'basic') f.push(fld('Benutzer', inp(a, 'user')), fld('Passwort', inp(a, 'password', { type: 'password', placeholder: a.secret_set ? '(gespeichert – leer = behalten)' : '' })));
    if (a.auth === 'token') f.push(fld('Token', inp(a, 'token', { type: 'password', placeholder: a.secret_set ? '(gespeichert – leer = behalten)' : '' })));
    nt.append(card(a.name || 'ntfy-' + (i + 1), a, sform.ntfy, f));
  });
  const wa = $('s-wa'); wa.replaceChildren();
  if (!sform.whatsapp.length) wa.append(h('p', { class: 'muted', text: 'Keine WhatsApp-Empfänger.' }));
  sform.whatsapp.forEach((w, i) => {
    const f = [fld('Name', inp(w, 'name', { placeholder: 'whatsapp-' + (i + 1) })),
      fld('Anbieter', sel(w, 'provider', [['waha', 'WAHA (eigenes Gateway)'], ['callmebot', 'CallMeBot (Internetdienst)']])),
      fld('Empfänger (Rufnummer international, z. B. 491701234567)', inp(w, 'to'))];
    if (w.provider === 'waha') f.push(fld('WAHA-Adresse', inp(w, 'url', { placeholder: 'http://192.168.178.20:3000' })), fld('Sitzung', inp(w, 'session', { placeholder: 'default' })));
    f.push(fld(w.provider === 'waha' ? 'API-Key (optional)' : 'API-Key (Pflicht)', inp(w, 'apikey', { type: 'password', placeholder: w.secret_set ? '(gespeichert – leer = behalten)' : '' })));
    wa.append(card(w.name || 'whatsapp-' + (i + 1), w, sform.whatsapp, f));
  });
  updateStates(sdata && sdata.notify);
  sButtons();
}
function updateStates(n) {
  if (!n) return;
  for (const a of n.accounts) {
    const el = a.id && $('st-' + a.id); if (!el) continue;
    el.className = 'small ' + (a.last_error ? 'bad-t' : 'muted');
    el.textContent = a.last_error ? 'Fehler: ' + a.last_error : a.last_ok ? 'zuletzt gesendet ' + a.last_ok : 'noch nichts gesendet';
  }
}
async function loadSettings() {
  try { sdata = await api('/api/settings'); sform = toForm(sdata.config); ssaved = JSON.stringify(sform); renderSettings(); }
  catch (e) { $('s-msg').textContent = e.message; }
}
$('s-prio-alert').onchange = () => { sform.prio_alert = parseInt($('s-prio-alert').value, 10); sButtons(); };
$('s-prio-ok').onchange = () => { sform.prio_ok = parseInt($('s-prio-ok').value, 10); sButtons(); };
$('s-wa-only').onchange = () => { sform.whatsapp_alerts_only = $('s-wa-only').checked; sButtons(); };
$('s-add-ntfy').onclick = () => { if (sform.ntfy.length >= 9) return; sform.ntfy.push({ id: '', name: '', url: '', topic: '', tags: '', auth: 'none', user: '', password: '', token: '' }); renderSettings(); };
$('s-add-wa').onclick = () => { if (sform.whatsapp.length >= 9) return; sform.whatsapp.push({ id: '', name: '', provider: 'waha', to: '', url: '', session: 'default', apikey: '' }); renderSettings(); };
$('s-discard').onclick = () => { sform = toForm(sdata.config); renderSettings(); $('s-msg').textContent = ''; };
$('s-save').onclick = async () => {
  try {
    sdata = await api('/api/settings', { body: sform });
    sform = toForm(sdata.config); ssaved = JSON.stringify(sform); renderSettings();
    $('s-msg').textContent = 'Gespeichert – gilt sofort.'; $('s-msg').className = 'stat ok-t';
  } catch (e) { $('s-msg').textContent = e.message; $('s-msg').className = 'stat bad-t'; }
};
$('s-test').onclick = async () => {
  $('s-msg').className = 'stat'; $('s-msg').textContent = 'sende …';
  try {
    const j = await api('/api/notify/test', { body: {} });
    $('s-msg').textContent = j.results.map((r) => r.name + ': ' + (r.ok ? 'ok' : 'Fehler')).join(', ');
    sdata.notify = j; updateStates(j); pollMon();
  } catch (e) { $('s-msg').textContent = e.message; }
};
$('w-interval').oninput = () => { wform.interval = parseInt($('w-interval').value, 10) || 60; updateDirty(); };
$('w-confirm').oninput = () => { wform.confirm = parseInt($('w-confirm').value, 10) || 1; updateDirty(); };
$('w-only-warn').onchange = () => wdata && renderWatch();
$('w-discard').onclick = () => { wform = JSON.parse(JSON.stringify(wdata.config)); wdirty = false; renderWatch(); };
$('w-save').onclick = async () => {
  try {
    const j = await api('/api/watch/config', { body: wform });
    wform = j.config; wsaved = cfgKey(j.config); wdirty = false;
    await loadWatch(); $('w-msg').textContent = 'Gespeichert – der Dienst übernimmt die Änderung sofort.';
  } catch (e) { $('w-msg').textContent = e.message; }
};

/* ---- Statusleiste und Tab-Markierung ---- */
let mon = null;
function renderStatus() {
  const c = $('conn'); c.replaceChildren();
  if (devError) c.append(dot('bad'), h('span', { class: 'bad-t', text: devError }));
  else c.append(dot(devices.length || $('updated').textContent ? 'ok' : ''), h('span', { class: 'ok-t', text: 'Verbunden' }));
  const m = $('mon'); m.replaceChildren();
  if (mon && mon.alive) m.append(dot('ok'), h('span', { text: 'Überwachung aktiv' }));
  else m.append(h('span', { class: 'muted', text: 'Überwachung inaktiv' }));
  $('tab-watch').classList.toggle('alarm', !!(mon && mon.alive && mon.problem));
  $('tab-watch').textContent = mon && mon.alive && mon.problem ? 'Überwachung (Problem)' : 'Überwachung';
}
async function pollMon() {
  try { mon = await api('/api/watch'); if (page === 'watch') { wdata = mon; if (!wdirty) { wform = JSON.parse(JSON.stringify(mon.config)); wsaved = cfgKey(mon.config); } renderWatch(); } if (page === 'settings' && sdata) { sdata.notify = mon.notify; updateStates(mon.notify); } } catch (e) { /* weiter */ }
  renderStatus();
}

/* ---- Zeitsteuerung ---- */
setInterval(pollMon, 3000);
setInterval(() => {
  const secs = Math.max(5, parseInt($('auto-secs').value, 10) || 30);
  if (page === 'devices' && $('auto').checked && Date.now() - lastLoad >= secs * 1000) loadDevices(false);
}, 1000);
document.addEventListener('keydown', (e) => { if (e.key === 'F5' && page === 'devices') { e.preventDefault(); loadDevices(true); } });
showPage(page); pollMon();
