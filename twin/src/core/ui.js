// Panels: controls on the left, the selected project with its numbers and receipts on the right.
// Modules do not touch the DOM, except inside a slot they asked for with ctx.ui.slot(name).

import { PALETTE } from './style.js';
import { formatValue, receiptOf, isUnverified, sourceText, externalUrl } from './numbers.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const keyLabel = (k) => ({ space: 'Space', left: '←', right: '→', up: '↑', down: '↓', escape: 'Esc' }[k] || String(k).toUpperCase());

export function createUI({ state, controls, modules, numbers, io, keys, legends, actions }) {
  for (const [k, v] of Object.entries(PALETTE)) document.documentElement.style.setProperty('--' + k, v);

  const root = document.getElementById('ui');
  root.innerHTML = `
    <aside id="panel">
      <header>
        <div class="brand">The Living City</div>
        <div class="sub">Valencia · digital twin</div>
      </header>
      <div class="seg" id="mode">
        <button id="mode-today" data-mode="today" aria-label="Show the city today">Today</button>
        <button id="mode-plan" data-mode="plan" aria-label="Show the plan">Plan</button>
        <kbd>P</kbd>
      </div>
      <h2>Worst cases</h2>
      <div id="control-list"></div>
      <button id="all" class="wide" aria-label="All worst cases on or off">All worst cases<kbd>0</kbd></button>
      <h2 id="layer-title" hidden>Layers</h2>
      <div id="layer-list"></div>
      <div id="slot-tour" class="slot"></div>
      <div id="legend"></div>
      <div id="status"></div>
      <footer>Click a project to see its numbers and the toolkit call behind each one. <button id="help-btn" class="link">Keys <kbd>?</kbd></button></footer>
    </aside>
    <aside id="card" hidden></aside>
    <div id="caption" hidden></div>
    <div id="toast" hidden></div>
    <div id="help" hidden></div>`;
  const $ = (sel) => root.querySelector(sel);
  const el = {
    panel: $('#panel'), mode: $('#mode'), list: $('#control-list'), layers: $('#layer-list'), layerTitle: $('#layer-title'), all: $('#all'), legend: $('#legend'),
    status: $('#status'), card: $('#card'), caption: $('#caption'), toast: $('#toast'), help: $('#help')
  };
  const slots = { tour: $('#slot-tour') };
  const extraStatus = new Map();
  let listSignature = '';
  let bars = [];

  // ---- events (delegated, the lists are rebuilt)
  el.mode.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-mode]');
    if (b) actions.set({ mode: b.dataset.mode });
  });
  for (const list of [el.list, el.layers]) {
    list.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-id]');
      if (b) actions.toggle(b.dataset.id);
    });
  }
  el.all.addEventListener('click', () => actions.allWorstCases());
  $('#help-btn').addEventListener('click', () => help());
  el.help.addEventListener('click', () => help(false));
  el.card.addEventListener('click', (e) => {
    if (e.target.closest('.close')) return actions.select(null);
    const r = e.target.closest('button[data-call]');
    if (r) showReceipt(r.dataset.call);
  });

  // ---- numbers
  function counterFor(c) {
    if (!c.counter) return '';
    const id = typeof c.counter === 'string' ? c.counter : c.counter[state.mode] ?? c.counter.today;
    if (!id) return '';
    const n = numbers.get(id);
    if (!n) return `<span class="num missing" title="${esc(id)} is not in data/numbers.json">no receipt</span>`;
    const receipt = receiptOf(n);
    // A counter shows a value only when the registry entry is verified and carries its receipt.
    if (!receipt || n.value == null) return `<span class="num missing" title="${esc(id)} is in the registry but not verified yet">no receipt</span>`;
    return `<span class="num" title="${esc(n.text || n.unit || '')} Receipt ${esc(receipt)}.">${esc(formatValue(n.value))}</span>`;
  }

  function sync() {
    // mode
    for (const b of el.mode.querySelectorAll('button[data-mode]')) b.classList.toggle('on', b.dataset.mode === state.mode);
    document.body.dataset.mode = state.mode;

    // worst-case list
    const signature = controls.map((c) => c.id).join('|') + '#' + state.mode + '#' + numbers.size;
    if (signature !== listSignature) {
      listSignature = signature;
      const isWorst = (c) => (c.group ?? 'worst') === 'worst';
      const row = (c) => `
          <button class="ctl" id="ctl-${esc(c.id)}" data-id="${esc(c.id)}" aria-label="${esc(c.label)}: on or off" style="--c:${esc(c.color || PALETTE.text)}">
            <span class="dot"></span>
            <span class="lbl">${esc(c.label)}${c.note ? `<small>${esc(c.note)}</small>` : ''}</span>
            ${counterFor(c)}
            ${c.key ? `<kbd>${esc(keyLabel(c.key))}</kbd>` : ''}
            <span class="bar"><i></i></span>
          </button>`;
      // worst cases first, then the other layers under their own heading
      el.list.innerHTML = controls.filter(isWorst).map(row).join('');
      el.layers.innerHTML = controls.filter((c) => !isWorst(c)).map(row).join('');
      el.layerTitle.hidden = !controls.some((c) => !isWorst(c));
      bars = controls.map((c) => ({ id: c.id, node: el.panel.querySelector(`button[data-id="${CSS.escape(c.id)}"] .bar i`) }));
    }
    for (const b of el.panel.querySelectorAll('button.ctl[data-id]')) {
      b.classList.toggle('on', !!state.on[b.dataset.id]);
      b.setAttribute('aria-pressed', String(!!state.on[b.dataset.id]));
    }
    const worst = controls.filter((c) => (c.group ?? 'worst') === 'worst');
    el.all.classList.toggle('on', worst.length > 0 && worst.every((c) => state.on[c.id]));
    el.all.hidden = worst.length === 0;

    // legends
    el.legend.innerHTML = (legends() || []).filter(Boolean).map((h) => `<div class="legend-block">${h}</div>`).join('');

    // status
    const lines = [];
    for (const m of modules) {
      if (m.status === 'loading') lines.push(`<div class="st loading">Loading ${esc(m.id)}…</div>`);
      if (m.status === 'failed') lines.push(`<div class="st bad">${esc(m.id)} failed: ${esc(m.error && m.error.message)}</div>`);
    }
    for (const [, s] of extraStatus) lines.push(`<div class="st ${s.bad ? 'bad' : ''}">${esc(s.text)}</div>`);
    if (!numbers.available) lines.push('<div class="st warn">data/numbers.json is missing: counters show no value</div>');
    el.status.innerHTML = lines.join('');
    tick();
  }

  /** Per frame: the playback bars under the worst cases. */
  function tick() {
    for (const b of bars) if (b.node) b.node.style.transform = `scaleX(${state.progress[b.id] ?? 0})`;
  }

  // ---- card
  function rowHTML(row) {
    let { value, unit, receipt } = row;
    let missing = false;
    let unverified = false;
    let origin = '';
    let link = '';
    let hint = '';
    if (row.number) {
      const n = numbers.get(row.number);
      if (n) {
        value = n.value;
        unit = unit ?? n.unit;
        receipt = receiptOf(n);
        unverified = isUnverified(n);
        hint = n.text || '';
        link = externalUrl(n) || '';
        if (!receipt && !unverified) origin = sourceText(n);
      } else missing = true;
    }
    let val;
    if (missing) val = `<span class="badge missing" title="${esc(row.number)} is not in data/numbers.json">receipt missing</span>`;
    else if (row.number && value == null) val = '<span class="badge pending">not verified yet</span>';
    else val = `<b>${esc(formatValue(value))}</b>${unit ? ` <span class="unit">${esc(unit)}</span>` : ''}`;
    let proof = '';
    if (!missing && !(row.number && value == null)) {
      if (receipt) proof = `<button class="receipt" data-call="${esc(receipt)}" title="Show the logged toolkit call">${esc(receipt)}</button>`;
      else if (link) proof = `<a class="source-note" href="${esc(link)}" target="_blank" rel="noopener">external source: ${esc(origin || link)}</a>`;
      else if (unverified) proof = '<span class="badge pending">not verified yet</span>';
      else if (origin) proof = `<span class="source-note">source: ${esc(origin)}</span>`;
      else if (row.status) proof = `<span class="badge pending">${esc(row.status)}</span>`;
      else if (receipt === null) proof = '<span class="badge pending">no receipt yet</span>';
    }
    return `<div class="row"${hint ? ` title="${esc(hint)}"` : ''}><span class="label">${esc(row.label)}</span><span class="val">${val}</span><span class="proof">${proof}</span></div>`;
  }

  /**
   * card = {
   *   kicker, title, rows: [{label, value, unit, receipt, status} | {label, number}], note, source
   * }
   * receipt: a call_id shows a chip; null shows "no receipt yet"; undefined shows nothing (plain facts).
   * number: an id in data/numbers.json; value, unit and receipt come from there.
   */
  function card(c) {
    if (!c) {
      el.card.hidden = true;
      el.card.innerHTML = '';
      return;
    }
    el.card.hidden = false;
    el.card.innerHTML = `
      <button class="close" id="card-close" aria-label="Close" title="Close (Esc)">×</button>
      ${c.kicker ? `<div class="kicker">${esc(c.kicker)}</div>` : ''}
      <h3>${esc(c.title || '')}</h3>
      <div class="rows">${(c.rows || []).map(rowHTML).join('')}</div>
      ${c.note ? `<p class="note">${esc(c.note)}</p>` : ''}
      <div class="receipt-detail" hidden></div>
      ${c.source ? `<div class="source">source: ${esc(c.source)}</div>` : ''}`;
  }

  async function showReceipt(callId) {
    const box = el.card.querySelector('.receipt-detail');
    if (!box) return;
    box.hidden = false;
    box.innerHTML = `<div class="rd-head">call ${esc(callId)}…</div>`;
    const rec = await io.calllog.get(callId);
    if (!rec) {
      box.innerHTML = `<div class="rd-head">call_id ${esc(callId)}</div><div class="rd-foot">not found in data/calllog.jsonl</div>`;
      return;
    }
    const when = String(rec.ts_utc || '').replace('T', ' ').slice(0, 19);
    const summary = rec.response && rec.response.summary ? `<div class="rd-sum">${esc(rec.response.summary)}</div>` : '';
    box.innerHTML = `
      <div class="rd-head">${esc(rec.tool)} · data ${esc(rec.data_version || '?')} · ${esc(when)} UTC</div>
      ${summary}
      <pre>${esc(JSON.stringify(rec.args, null, 1))}</pre>
      <div class="rd-foot">call_id ${esc(callId)} · data/calllog.jsonl</div>`;
  }

  // ---- small pieces
  function slot(name) {
    if (!slots[name]) {
      const d = document.createElement('div');
      d.className = 'slot';
      d.id = 'slot-' + name;
      el.panel.insertBefore(d, el.legend);
      slots[name] = d;
    }
    return slots[name];
  }

  function caption(html) {
    el.caption.hidden = !html;
    el.caption.innerHTML = html || '';
  }

  let toastTimer = 0;
  function toast(text, ms = 2600) {
    el.toast.hidden = false;
    el.toast.textContent = text;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (el.toast.hidden = true), ms);
  }

  function status(key, text, bad = false) {
    if (text) extraStatus.set(key, { text, bad });
    else extraStatus.delete(key);
    sync();
  }

  function setHidden(hidden) {
    document.body.classList.toggle('ui-hidden', hidden ?? !document.body.classList.contains('ui-hidden'));
  }

  function help(show) {
    const open = show ?? el.help.hidden;
    el.help.hidden = !open;
    if (open) {
      el.help.innerHTML = `<div class="help-box"><h3>Keys</h3>${keys
        .list()
        .map((k) => `<div class="hk"><kbd>${esc(keyLabel(k.key))}</kbd><span>${esc(k.description)}</span></div>`)
        .join('')}<p>Drag to move, right-drag or Ctrl-drag to rotate and tilt, scroll to zoom. Click a project for its numbers.</p></div>`;
    }
  }

  return { sync, tick, card, slot, caption, toast, status, setHidden, help };
}
