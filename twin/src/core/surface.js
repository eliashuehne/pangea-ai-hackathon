// The surface "one bar" (design study O2, chosen by Johannes on 5 December 2026):
// one bar at the bottom, one statement at the top that changes with the selection.
// It has the interface of createUI in ui.js, so main.js can use either. ?skin=o2 selects it.
//
// Kept from ui.js:
//   - a number comes from data/numbers.json by id or from a row of a card, and opens its receipt on click
//   - a missing registry id shows "receipt missing", an unverified one "not verified yet"
//   - the legends of the modules stay one click away, in the sheet "About the data"
//   - ?ui=0 and the key H hide everything but the caption; the selectors of twin/README.md stay
//     (#mode-today, #mode-plan, #ctl-<id>, #all, #card-close)

import { PALETTE } from './style.js';
import { formatValue, receiptOf, isUnverified, sourceText, externalUrl } from './numbers.js';

// Ids in data/numbers.json that the statements use.
const FIG = {
  population: 'valencia.city.population.residents',
  anyToday: 'valencia.today.any_zone.residents_about',
  anyPlan: 'valencia.plan.any_zone.residents',
  moves: 'valencia.plan.moves.residents',
  moveMean: 'valencia.plan.moves.mean_distance_m',
  heatGrain: 'valencia.limits.hot_days.grain_km'
};
const ROWS_SHOWN = 5; // rows of a card that show without a click
const ATTRIBUTION = 'Obra derivada de PNOA 2024 CC-BY 4.0 scne.es';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const keyLabel = (k) => ({ space: 'Space', left: '←', right: '→', up: '↑', down: '↓', escape: 'Esc', pagedown: 'Page down', pageup: 'Page up' }[k] || String(k).toUpperCase());
const clock = (s) => `${Math.floor(Math.max(0, Math.round(s)) / 60)}:${String(Math.max(0, Math.round(s)) % 60).padStart(2, '0')}`;

const svg = (d, extra = '') => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${d}</svg>`;
const ICON = {
  river: svg('<path d="M3 8.5c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/><path d="M3 13.3c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/><path d="M3 18.1c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/>'),
  coast: svg('<path d="M3 17.5c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/><path d="M3 21c1.8 0 1.8-1.6 3.6-1.6S8.4 21 10.2 21s1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/><path d="M12 12V3.5"/><path d="M8.5 7 12 3.5 15.5 7"/>'),
  fire: svg('<path d="M12 3c.6 3.2 4.8 4.7 4.8 9.6a4.8 4.8 0 0 1-9.6 0c0-1.7.6-3 1.7-4.1.2 1.500.9 2.3 1.7 2.5C10.3 8.3 10.6 5.3 12 3Z"/>'),
  heat: svg('<circle cx="12" cy="12" r="3.6"/><path d="M12 3.2v2M12 18.8v2M3.2 12h2M18.8 12h2M5.8 5.8l1.4 1.4M16.8 16.8l1.4 1.4M5.8 18.2l1.4-1.4M16.800 7.2l1.4-1.4"/>'),
  aerial: svg('<rect x="3.5" y="4.5" width="17" height="15" rx="3"/><path d="m3.8 16.2 4.7-4.7 3.6 3.6 2.7-2.7 5.4 5.4"/><circle cx="15.6" cy="9" r="1.3"/>'),
  play: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M8 5.3v13.4a.8.8 0 0 0 1.2.7l10.6-6.7a.8.8 0 0 0 0-1.4L9.2 4.600A.8.8 0 0 0 8 5.3Z" fill="currentColor"/></svg>',
  pause: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="6.5" y="5" width="3.8" height="14" rx="1.2" fill="currentColor"/><rect x="13.7" y="5" width="3.8" height="14" rx="1.2" fill="currentColor"/></svg>',
  more: '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><circle cx="5.5" cy="12" r="1.7" fill="currentColor"/><circle cx="12" cy="12" r="1.7" fill="currentColor"/><circle cx="18.5" cy="12" r="1.7" fill="currentColor"/></svg>',
  close: svg('<path d="m6.5 6.5 11 11M17.5 6.5l-11 11"/>', 'width="15" height="15"'),
  chevron: svg('<path d="m9.5 6 6 6-6 6"/>', 'width="16" height="16"'),
  check: svg('<path d="m5.5 12.5 4.2 4.2 8.8-9.4"/>', 'width="14" height="14" stroke-width="2.4"')
};

export function createSurface({ state, controls, modules, numbers, io, keys, legends, actions, shared = {} }) {
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = new URL('./surface.css', import.meta.url).href;
  document.head.appendChild(css);
  document.body.dataset.skin = 'o2';
  document.body.classList.add('skin-o2');
  // ?cap=film: the caption of the flight without a box, for the film (design study O3)
  if (new URLSearchParams(location.search).get('cap') === 'film') document.body.dataset.cap = 'film';
  // The modules write legends and slot contents with the palette variables of ui.js.
  for (const [k, v] of Object.entries(PALETTE)) document.documentElement.style.setProperty('--' + k, v);
  for (const [k, v] of Object.entries({ text: '#1b1f24', muted: 'rgba(27, 31, 36, 0.66)', line: 'rgba(0, 0, 0, 0.08)', 'line-strong': 'rgba(0, 0, 0, 0.16)', warn: '#a85a00', bad: '#c0392b' })) {
    document.documentElement.style.setProperty('--' + k, v);
  }

  const root = document.getElementById('ui');
  root.innerHTML = `
    <section id="say" class="material" hidden><div id="say-body"></div><div id="say-slots"></div></section>
    <div id="notices"></div>
    <nav id="bar" class="material" aria-label="Worst cases, plan, aerial photo and flight"></nav>
    <div id="menu" class="material" hidden></div>
    <div id="veil" hidden></div>
    <div id="caption" class="material" hidden></div>
    <div id="toast" hidden></div>
    <div id="about" hidden></div>
    <div id="slot-tour" class="slot" hidden></div>
    <div id="attribution" hidden>${esc(ATTRIBUTION)}</div>`;
  const $ = (sel) => root.querySelector(sel);
  const el = {
    say: $('#say'), sayBody: $('#say-body'), saySlots: $('#say-slots'), notices: $('#notices'), bar: $('#bar'), menu: $('#menu'),
    caption: $('#caption'), veil: $('#veil'), toast: $('#toast'), about: $('#about'), attribution: $('#attribution')
  };
  const slots = { tour: $('#slot-tour') }; // the flight draws its own panel there; this surface shows a player instead
  const extraStatus = new Map();
  const calls = new Map(); // call id -> logged call, or null when the log has none
  const view = { card: null, cardNo: 0, receipt: null, fold: null, menu: false, about: false, caption: '', captionOff: false };
  let bars = [];
  let stateSig = '';
  let flying = false;

  const written = new Map();
  /** Write the HTML of a part only when it changed. Returns true when it wrote. */
  function setHTML(node, html) {
    if (written.get(node) === html) return false;
    written.set(node, html);
    node.innerHTML = html;
    return true;
  }

  const isWorst = (c) => (c.group ?? 'worst') === 'worst';
  const tour = () => shared.tour || null;
  const flightState = () => {
    const t = tour();
    return t && t.state ? t.state() : null;
  };

  // ---------------------------------------------------------------- numbers and receipts
  const flag = (text, title = '') => `<span class="flag"${title ? ` title="${esc(title)}"` : ''}>${esc(text)}</span>`;
  const unitHTML = (unit) => (unit && unit !== 'count' ? ` <span class="unit">${esc(unit)}</span>` : '');
  const isOpen = (r) => !!view.receipt && JSON.stringify(view.receipt) === JSON.stringify(r);

  /** A number from the registry: a button that opens its receipt. Missing or unverified entries say so. */
  function num(id, tone = '') {
    const n = numbers.get(id);
    if (!n) return flag('receipt missing', `${id} is not in data/numbers.json`);
    if (n.value == null || isUnverified(n)) return flag('not verified yet', `${id} is in the registry but not verified yet`);
    const text = esc(formatValue(n.value));
    if (!receiptOf(n) && !externalUrl(n)) return `<span class="num ${tone}">${text}</span>${flag('no receipt')}`;
    return `<button class="num ${tone}${isOpen({ ids: [id] }) ? ' open' : ''}" data-nums="${esc(id)}" title="Show the receipt">${text}</button>`;
  }
  const value = (id) => {
    const n = numbers.get(id);
    return n && !isUnverified(n) && typeof n.value === 'number' ? n.value : null;
  };

  /** The difference between two registry numbers. Its receipt lists both inputs. */
  function delta(fromId, toId, words) {
    const a = value(fromId);
    const b = value(toId);
    if (a == null || b == null) return '';
    const d = b - a;
    const sign = d < 0 ? '−' : d > 0 ? '+' : '';
    return `<button class="delta" data-nums="${esc(fromId)},${esc(toId)}" title="Show both receipts">${sign}${esc(formatValue(Math.abs(d)))}</button><span class="delta-words">${esc(words)}</span>`;
  }

  /** The value of a card row: {html, raw, flagText}. Rows are those of the card contract in twin/README.md. */
  function rowValue(row, { unit = true } = {}) {
    if (row.number) {
      const n = numbers.get(row.number);
      if (!n) return { html: flag('receipt missing', `${row.number} is not in data/numbers.json`), raw: null };
      if (n.value == null) return { html: flag('not verified yet'), raw: null };
      return { html: num(row.number) + (unit ? unitHTML(row.unit ?? n.unit) : ''), raw: n.value };
    }
    const text = esc(formatValue(row.value));
    const u = unit ? unitHTML(row.unit) : '';
    if (row.receipt) {
      const r = { call: String(row.receipt), what: row.label };
      return { html: `<button class="num${isOpen(r) ? ' open' : ''}" data-call="${esc(r.call)}" data-what="${esc(r.what)}" title="Show the receipt">${text}</button>${u}`, raw: row.value };
    }
    if (row.status) {
      const r = { none: row.status, what: row.label };
      return { html: `<button class="num norec${isOpen(r) ? ' open' : ''}" data-none="${esc(r.none)}" data-what="${esc(r.what)}" title="No receipt: ${esc(row.status)}">${text}</button>${u}`, raw: row.value, flagText: row.status };
    }
    if (row.receipt === null) return { html: `${text}${u}`, raw: row.value, flagText: 'no receipt yet' };
    return { html: `${text}${u}`, raw: row.value };
  }

  function callHTML(callId) {
    if (!calls.has(callId)) return `<div class="rc-call"><div class="rc-id">call_id ${esc(callId)} · reading data/calllog.jsonl</div></div>`;
    const rec = calls.get(callId);
    if (!rec) return `<div class="rc-call"><div class="rc-id">call_id ${esc(callId)}</div><div class="rc-meta">not found in data/calllog.jsonl</div></div>`;
    const when = String(rec.ts_utc || '').replace('T', ' ').slice(0, 16);
    const args = Object.entries(rec.args || {})
      .map(([k, v]) => `${k} ${typeof v === 'object' ? JSON.stringify(v) : v}`)
      .join(' · ');
    const summary = rec.response && rec.response.summary ? String(rec.response.summary) : '';
    return `<div class="rc-call">
      <div class="rc-head"><b>${esc(rec.tool)}</b><span>data ${esc(rec.data_version || '?')}</span><span>${esc(when)} UTC</span></div>
      ${summary ? `<div class="rc-meta">Answer: ${esc(summary)}</div>` : ''}
      ${args ? `<div class="rc-meta">Arguments: ${esc(args)}</div>` : ''}
      <div class="rc-id">call_id ${esc(callId)} · data/calllog.jsonl</div>
    </div>`;
  }

  function receiptHTML() {
    const r = view.receipt;
    if (!r) return '';
    const close = `<button class="x small" data-act="close-receipt" aria-label="Close the receipt">${ICON.close}</button>`;
    if (r.none) {
      const note = view.card && view.card.note ? ` ${view.card.note}` : '';
      return `<div class="rcpt is-none" role="region" aria-label="No receipt"><div class="rc-title">No receipt${close}</div><div class="rc-item"><div class="rc-what">${esc(r.what || '')}</div><div class="rc-call">This value is marked “${esc(r.none)}”.${esc(note)}</div></div></div>`;
    }
    let body = '';
    if (r.ids) {
      body = r.ids
        .map((id) => {
          const n = numbers.get(id);
          if (!n) return '';
          const call = receiptOf(n);
          const link = externalUrl(n);
          const origin = n.source && typeof n.source === 'object' && (n.source.kind === 'script' || n.source.kind === 'calc') ? sourceText(n) : '';
          return `<div class="rc-item"><div class="rc-what"><b>${esc(formatValue(n.value))}${n.unit && n.unit !== 'count' ? ' ' + esc(n.unit) : ''}</b> ${esc(n.text || '')}</div>
            ${origin ? `<div class="rc-call">Computed by ${esc(origin)}</div>` : ''}
            ${call ? callHTML(call) : link ? `<div class="rc-call">External source: <a href="${esc(link)}" target="_blank" rel="noopener">${esc(sourceText(n) || link)}</a></div>` : ''}</div>`;
        })
        .join('');
    } else if (r.call) {
      body = `<div class="rc-item"><div class="rc-what">${esc(r.what || '')}</div>${callHTML(r.call)}</div>`;
    }
    return `<div class="rcpt" role="region" aria-label="Receipt"><div class="rc-title">${ICON.check}Receipt${close}</div>${body}</div>`;
  }

  function openReceipt(r) {
    view.receipt = isOpen(r) ? null : r;
    const ids = !view.receipt ? [] : r.call ? [r.call] : (r.ids || []).map((id) => receiptOf(numbers.get(id))).filter(Boolean);
    for (const id of ids) {
      if (calls.has(id)) continue;
      Promise.resolve(io.calllog.get(id))
        .then((rec) => calls.set(id, rec || null), () => calls.set(id, null))
        .then(() => renderSay());
    }
    renderSay();
  }

  // ---------------------------------------------------------------- the topic: one statement for the current selection
  function compare(rows, deltaHTML, color) {
    const max = Math.max(1, ...rows.map((r) => Math.abs(r.value) || 0));
    return `<div class="cmp" style="--c:${esc(color || 'var(--ink-3)')}">${rows
      .map(
        (r) => `<div class="cmp-row${r.plan ? ' is-plan' : ''}${r.active ? ' is-active' : ''}"><span class="cmp-l">${esc(r.label)}</span><span class="cmp-bar"><i style="width:${((100 * (Math.abs(r.value) || 0)) / max).toFixed(2)}%"></i></span><span class="cmp-v">${r.html}${r.flag ? flag(r.flag) : ''}</span></div>`
      )
      .join('')}${deltaHTML ? `<div class="cmp-delta">${deltaHTML}</div>` : ''}</div>`;
  }
  const counterIds = (c) => (typeof c.counter === 'string' ? { today: c.counter } : c.counter || {});
  const zoneOf = (c) => (/zone$/i.test(c.label) ? c.label.toLowerCase() : `${c.label.toLowerCase()} zone`);
  const todayPlan = (ids, plan, color, words) =>
    compare(
      [
        { label: 'Today', value: value(ids.today), html: num(ids.today), active: !plan },
        { label: 'Plan', value: value(ids.plan), html: num(ids.plan), plan: true, active: plan }
      ],
      delta(ids.today, ids.plan, words),
      color
    );

  function topic() {
    if (view.card) return objectTopic(view.card);
    const plan = state.mode === 'plan';
    const worst = controls.filter(isWorst);
    const on = worst.filter((c) => state.on[c.id]);
    if (on.length === 1) {
      const c = on[0];
      const ids = counterIds(c);
      const head = { color: c.color, kicker: c.label, sub: c.note };
      if (!ids.today) {
        // A worst case without a count of residents. The heat layer has one cell size for the whole city.
        const lead = c.id === 'heat' && numbers.get(FIG.heatGrain) ? `The heat layer covers the whole city. Its cells are ${num(FIG.heatGrain)} km wide.` : `${esc(c.label)}: ${esc(c.note || 'no count of residents')}.`;
        return { ...head, lead };
      }
      return {
        ...head,
        lead: plan && ids.plan ? `In the plan, ${num(ids.plan, 'is-plan')} residents live in the ${esc(zoneOf(c))}. Today ${num(ids.today)} do.` : `${num(ids.today)} residents live in the ${esc(zoneOf(c))} today.`,
        cmp: ids.plan ? todayPlan(ids, plan, c.color, 'residents in the zone with the plan') : ''
      };
    }
    if (on.length > 1) {
      const counted = worst.filter((c) => counterIds(c).today);
      const all = counted.length > 0 && counted.every((c) => state.on[c.id]);
      const names = on.map((c) => c.label);
      const lines = on
        .filter((c) => counterIds(c).today)
        .map((c) => {
          const ids = counterIds(c);
          return `<span class="dot" style="--c:${esc(c.color)}"></span><b>${esc(c.label)}</b> ${num(ids.today)} residents in the zone today${ids.plan ? `, <span class="is-plan">${num(ids.plan)} in the plan</span>` : ''}`;
        });
      if (!all) return { color: 'var(--ink-3)', kicker: 'Worst cases', sub: '', lead: `${esc(names.slice(0, -1).join(', '))} and ${esc(names[names.length - 1])} are on.`, lines };
      return {
        color: 'var(--ink-3)', kicker: 'All counted zones', sub: '',
        lead: plan ? `In the plan, ${num(FIG.anyPlan, 'is-plan')} residents live in a hazard zone. Today about ${num(FIG.anyToday)} do.` : `About ${num(FIG.anyToday)} residents live in at least one of these zones today.`,
        cmp: todayPlan({ today: FIG.anyToday, plan: FIG.anyPlan }, plan, null, 'residents in a hazard zone with the plan'),
        lines
      };
    }
    if (plan) {
      return {
        color: 'var(--plan-ink)', kicker: 'Plan', sub: '',
        lead: `In the plan, ${num(FIG.anyPlan, 'is-plan')} residents live in a hazard zone. Today about ${num(FIG.anyToday)} do.`,
        cmp: todayPlan({ today: FIG.anyToday, plan: FIG.anyPlan }, true, null, 'residents in a hazard zone with the plan'),
        lines: [`${num(FIG.moves)} residents move, ${num(FIG.moveMean)} m on average.`]
      };
    }
    const part = value(FIG.anyToday);
    const whole = value(FIG.population);
    return {
      city: true, color: 'var(--ink-3)', kicker: '', sub: '',
      lead: `Valencia has ${num(FIG.population)} residents. About ${num(FIG.anyToday)} of them live in a hazard zone today.`,
      share: part != null && whole ? (100 * part) / whole : null
    };
  }

  /**
   * A clicked object. The card comes from a module: {kicker, title, rows, note, source}.
   * A card may bring its own sentence in `lead`. A district of the plan gets a sentence and a comparison
   * from its rows here, until the plan module sets them itself.
   */
  function objectTopic(c) {
    const rows = (c.rows || []).filter(Boolean);
    const find = (label) => rows.find((r) => r.label === label);
    const used = new Set();
    let lead = c.lead ? esc(c.lead) : '';
    let cmp = '';
    const inPlan = find('Residents in the plan');
    const today = find('Residents here today');
    const movedIn = find('Residents moving in');
    if (!lead && inPlan && today && movedIn) {
      const a = rowValue(today, { unit: false });
      const b = rowValue(inPlan, { unit: false });
      const m = rowValue(movedIn, { unit: false });
      lead = `${b.html} residents live here in the plan. ${m.html} of them move in.`;
      cmp = compare(
        [
          { label: 'Today', value: a.raw, html: a.html, flag: a.flagText },
          { label: 'Plan', value: b.raw, html: b.html, flag: b.flagText, plan: true, active: true }
        ],
        typeof m.raw === 'number' ? `<span class="delta is-static">+${esc(formatValue(m.raw))}</span><span class="delta-words">residents move in</span>` : '',
        'var(--ink-3)'
      );
      [inPlan, today, movedIn].forEach((r) => used.add(r));
    }
    return { object: true, color: 'var(--plan-ink)', kicker: c.kicker || '', title: c.title || '', lead, cmp, rows: rows.filter((r) => !used.has(r)), note: c.note || '', source: c.source || '' };
  }

  const rowHTML = (r) => {
    const v = rowValue(r);
    return `<div class="fig"><span>${esc(r.label)}</span><span class="fig-v">${v.html}${v.flagText ? flag(v.flagText) : ''}</span></div>`;
  };

  function sayHTML(t) {
    const fold = (id, label, act = 'fold') => `<button class="fold${view.fold === id ? ' open' : ''}" data-act="${act}" data-fold="${id}">${esc(label)}${ICON.chevron}</button>`;
    const rows = t.rows || [];
    const shown = t.lead ? [] : rows.slice(0, ROWS_SHOWN);
    const rest = rows.slice(shown.length);
    const folds = [];
    if (rest.length) folds.push(fold('figures', `All figures (${rest.length})`));
    if (t.note) folds.push(fold('note', 'How this was checked'));
    if (!t.city) folds.push(fold('about', 'Assumptions and data limits', 'about'));
    const head = t.object
      ? `<div class="head"><span class="dot"></span><span>${t.lead ? `<b>${esc(t.title)}</b> · ` : ''}${esc(t.kicker)}</span><button class="x" id="card-close" data-act="close" aria-label="Close" title="Close (Esc)">${ICON.close}</button></div>${t.lead ? '' : `<h2 class="title">${esc(t.title)}</h2>`}`
      : t.kicker
        ? `<div class="head"><span class="dot"></span><b>${esc(t.kicker)}</b>${t.sub ? `<span>${esc(t.sub)}</span>` : ''}</div>`
        : '';
    return `${head}
      ${t.lead ? `<p class="lead">${t.lead}</p>` : ''}
      ${t.share != null ? `<div class="share" title="Share of the residents who live in a hazard zone today"><i style="width:${t.share.toFixed(2)}%"></i></div>` : ''}
      ${t.cmp || ''}
      ${(t.lines || []).map((l) => `<p class="line">${l}</p>`).join('')}
      ${shown.length ? `<div class="figs">${shown.map(rowHTML).join('')}</div>` : ''}
      ${receiptHTML()}
      ${folds.length ? `<div class="folds">${folds.join('')}</div>` : ''}
      ${view.fold === 'figures' && rest.length ? `<div class="figs">${rest.map(rowHTML).join('')}</div>` : ''}
      ${view.fold === 'note' && t.note ? `<p class="note">${esc(t.note)}</p>` : ''}
      ${t.object && t.source ? `<p class="note">Source: ${esc(t.source)}</p>` : ''}`;
  }

  // ---------------------------------------------------------------- render
  const captionShown = () => !!view.caption && !view.captionOff;

  function renderSay() {
    const t = topic();
    // One statement at a time: while the flight's caption shows, the statement steps back. An open object stays.
    el.say.hidden = captionShown() && !view.card;
    el.say.classList.toggle('has-detail', !!view.card);
    el.say.style.setProperty('--c', t.color || 'var(--ink-3)');
    if (setHTML(el.sayBody, sayHTML(t))) {
      // restart the short fade of the statement
      el.sayBody.style.animation = 'none';
      void el.sayBody.offsetWidth;
      el.sayBody.style.animation = '';
    }
  }

  function renderBar() {
    const st = flightState();
    flying = !!st && st.phase === 'run';
    el.bar.classList.toggle('is-player', flying);
    if (flying) {
      const t = tour();
      setHTML(
        el.bar,
        `<button class="round" id="flight" data-act="flight" aria-label="Pause the flight" title="Pause (Space)">${ICON.pause}</button>
        <span class="scenes">${t.scenes.map((s, i) => `<i data-i="${i}" style="flex:${s.duration_s}" title="${esc(s.title || s.id)}"><b></b></i>`).join('')}</span>
        <span class="player-time" id="flight-time"></span>`
      );
      bars = [];
      return;
    }
    const worst = controls.filter(isWorst);
    const chip = (c) => `<button class="chip${state.on[c.id] ? ' on' : ''}" id="ctl-${esc(c.id)}" data-id="${esc(c.id)}" style="--c:${esc(c.color || 'var(--ink)')}" aria-pressed="${!!state.on[c.id]}" aria-label="${esc(c.label)}: on or off" title="${esc(c.label)}${c.note ? `: ${esc(c.note)}` : ''}${c.key ? ` (${esc(keyLabel(c.key))})` : ''}">${ICON[c.id] || '<span class="dot"></span>'}<span>${esc(c.label)}</span><span class="bar"><i></i></span></button>`;
    const layersOn = controls.filter((c) => !isWorst(c) && state.on[c.id]).length;
    const html = `<div class="chips">${worst.map(chip).join('')}</div>
      <span class="sep"></span>
      <div class="seg" id="mode" role="group" aria-label="Today or plan">
        <button id="mode-today" data-mode="today" aria-pressed="${state.mode === 'today'}" aria-label="Show the city today" title="Today (P)">Today</button>
        <button id="mode-plan" data-mode="plan" aria-pressed="${state.mode === 'plan'}" aria-label="Show the plan" title="Plan (P)">Plan</button>
      </div>
      <span class="sep"></span>
      <button class="chip${state.aerial ? ' on' : ''}" id="aerial" data-act="aerial" style="--c:var(--accent)" aria-pressed="${!!state.aerial}" title="Map or aerial photo (A)">${ICON.aerial}<span>Aerial</span></button>
      <button class="chip primary" id="flight" data-act="flight" title="Start the flight (Space)">${ICON.play}<span>Flight</span></button>
      <button class="chip icon${view.menu ? ' on' : ''}" id="more" data-act="menu" style="--c:var(--ink-3)" aria-expanded="${view.menu}" aria-label="Layers and data" title="Layers and data">${ICON.more}${layersOn ? `<span class="count">${layersOn}</span>` : ''}</button>`;
    if (!setHTML(el.bar, html) && bars.length) return;
    bars = controls.map((c) => ({ id: c.id, node: el.bar.querySelector(`button[data-id="${CSS.escape(c.id)}"] .bar i`) })).filter((b) => b.node);
  }

  function renderMenu() {
    el.menu.hidden = !view.menu || flying;
    if (el.menu.hidden) return;
    const layers = controls.filter((c) => !isWorst(c));
    const row = (c) => `<button class="menu-row${state.on[c.id] ? ' on' : ''}" id="ctl-${esc(c.id)}" data-id="${esc(c.id)}" style="--c:${esc(c.color || 'var(--ink)')}" aria-pressed="${!!state.on[c.id]}" aria-label="${esc(c.label)}: on or off"><span class="tick">${state.on[c.id] ? ICON.check : ''}</span><span class="lbl">${esc(c.label)}${c.note ? `<small>${esc(c.note)}</small>` : ''}</span>${c.key ? `<kbd>${esc(keyLabel(c.key))}</kbd>` : ''}</button>`;
    const worst = controls.filter(isWorst);
    const anchor = el.bar.querySelector('#more');
    if (anchor) {
      const r = anchor.getBoundingClientRect();
      el.menu.style.right = `${Math.max(12, window.innerWidth - r.right - 6)}px`;
      el.menu.style.bottom = `${window.innerHeight - r.top + 12}px`;
    }
    setHTML(el.menu, `${layers.length ? `<div class="menu-title">Layers</div>${layers.map(row).join('')}<div class="menu-sep"></div>` : ''}
      <button class="menu-row${worst.length && worst.every((c) => state.on[c.id]) ? ' on' : ''}" id="all" data-act="all"><span class="tick"></span><span class="lbl">All worst cases</span><kbd>0</kbd></button>
      <button class="menu-row" data-act="about"><span class="tick"></span><span class="lbl">About the data</span><kbd>I</kbd></button>`);
  }

  function renderNotices() {
    const lines = [];
    const loading = modules.filter((m) => m.status === 'loading').map((m) => m.id);
    if (loading.length) lines.push(`<div class="notice is-loading">Loading ${esc(loading.join(', '))}</div>`);
    for (const m of modules) if (m.status === 'failed') lines.push(`<div class="notice is-bad">${esc(m.id)} failed: ${esc(m.error && m.error.message)}</div>`);
    for (const [, s] of extraStatus) lines.push(`<div class="notice${s.bad ? ' is-bad' : ''}">${esc(s.text)}</div>`);
    if (!numbers.available) lines.push('<div class="notice is-warn">data/numbers.json is missing: numbers show “receipt missing”</div>');
    setHTML(el.notices, lines.join(''));
  }

  function renderAbout() {
    el.about.hidden = !view.about;
    if (!view.about) return;
    const blocks = (legends() || []).filter(Boolean);
    setHTML(el.about, `<div class="scrim" data-act="about"></div>
      <section class="sheet material" role="dialog" aria-label="About the data">
        <header><h2>About the data</h2><button class="x" data-act="about" aria-label="Close">${ICON.close}</button></header>
        <div class="about-body">
          <div class="about-col">
            <h3>Assumptions and data limits of what is on screen</h3>
            ${blocks.length ? blocks.map((h) => `<div class="legend-block">${h}</div>`).join('') : '<p>No module has a legend for the current view.</p>'}
          </div>
          <div class="about-col narrow">
            <h3>Keys</h3>
            ${keys.list().map((k) => `<div class="key-row"><kbd>${esc(keyLabel(k.key))}</kbd><span>${esc(k.description)}</span></div>`).join('')}
            <p>Drag to move, right-drag or Ctrl-drag to rotate and tilt, scroll to zoom. Click an object for its numbers.</p>
            <h3>Receipts</h3>
            <p>Every number comes from data/numbers.json or from a data file read at run time. A click on a number shows the logged toolkit call behind it. A number without a verified entry shows “receipt missing” or “not verified yet”.</p>
          </div>
        </div>
      </section>`);
  }

  function renderCaption() {
    el.caption.hidden = !captionShown();
    el.veil.hidden = el.caption.hidden;
    if (!el.caption.hidden) setHTML(el.caption, view.caption);
  }

  function sync() {
    document.body.dataset.mode = state.mode;
    document.body.dataset.aerial = state.aerial ? '1' : '0';
    el.attribution.hidden = !state.aerial;
    const st = flightState();
    const nowFlying = !!st && st.phase === 'run';
    // A change of the switches by hand, while the flight does not run, puts the caption away.
    const sig = state.mode + '|' + controls.map((c) => (state.on[c.id] ? 1 : 0)).join('');
    if (sig !== stateSig) {
      if (stateSig && !nowFlying) view.captionOff = true;
      // the open receipt and the open fold belong to the statement that just changed
      if (!view.card) (view.receipt = null), (view.fold = null);
      stateSig = sig;
    }
    if (nowFlying) view.captionOff = false;
    renderBar();
    renderMenu();
    renderNotices();
    renderCaption();
    renderSay();
    renderAbout();
    tick();
  }

  /** Per frame: the playback under the worst cases, and the clock of the flight. */
  function tick() {
    for (const b of bars) b.node.style.transform = `scaleX(${state.progress[b.id] ?? 0})`;
    const st = flightState();
    const nowFlying = !!st && st.phase === 'run';
    if (nowFlying !== flying) return sync();
    if (!flying) return;
    const t = tour();
    const time = el.bar.querySelector('#flight-time');
    if (time) time.textContent = `${clock(st.total_t)} / ${clock(t.total_s)}`;
    for (const seg of el.bar.querySelectorAll('.scenes i')) {
      const i = Number(seg.dataset.i);
      const s = t.scenes[i];
      const share = i < st.index ? 1 : i > st.index ? 0 : Math.min(1, st.scene_t / s.duration_s);
      seg.firstElementChild.style.transform = `scaleX(${share})`;
    }
  }

  // ---------------------------------------------------------------- input
  function about(show) {
    view.about = show ?? !view.about;
    view.menu = false;
    renderMenu();
    renderBar();
    renderAbout();
  }

  root.addEventListener('click', (e) => {
    const b = e.target.closest('button, [data-act]');
    if (b && b.blur) b.blur(); // keep the keyboard on the page, so Space does not press the button again
    const n = e.target.closest('[data-nums]');
    if (n) return openReceipt({ ids: n.dataset.nums.split(',') });
    const c = e.target.closest('[data-call]');
    if (c) return openReceipt({ call: c.dataset.call, what: c.dataset.what });
    const z = e.target.closest('[data-none]');
    if (z) return openReceipt({ none: z.dataset.none, what: z.dataset.what });
    const seg = e.target.closest('.scenes i');
    if (seg) return tour() && tour().go(Number(seg.dataset.i));
    const m = e.target.closest('button[data-mode]');
    if (m) return actions.set({ mode: m.dataset.mode });
    const ctl = e.target.closest('button[data-id]');
    if (ctl) return actions.toggle(ctl.dataset.id);
    const a = e.target.closest('[data-act]');
    if (!a) return;
    const act = a.dataset.act;
    if (act === 'all') actions.allWorstCases();
    else if (act === 'aerial') actions.aerial && actions.aerial();
    else if (act === 'flight') tour() && tour().toggle();
    else if (act === 'about') about();
    else if (act === 'menu') (view.menu = !view.menu), renderMenu(), renderBar();
    else if (act === 'fold') (view.fold = view.fold === a.dataset.fold ? null : a.dataset.fold), renderSay();
    else if (act === 'close-receipt') (view.receipt = null), renderSay();
    else if (act === 'close') actions.select(null);
  });
  // a click outside the menu closes it
  document.addEventListener('pointerdown', (e) => {
    if (!view.menu || e.target.closest('#menu, #more')) return;
    view.menu = false;
    renderMenu();
    renderBar();
  });
  window.addEventListener('twin:tour', () => sync());
  keys.on('a', () => actions.aerial && actions.aerial(), 'Map or aerial photo');
  keys.on('i', () => about(), 'About the data');

  // ---------------------------------------------------------------- the interface of ui.js
  function card(c) {
    view.card = c || null;
    view.cardNo++;
    view.receipt = null;
    view.fold = null;
    if (c && !flying) view.captionOff = true;
    renderCaption();
    renderSay();
  }

  function slot(name) {
    if (!slots[name]) {
      const d = document.createElement('div');
      d.className = 'slot';
      d.id = 'slot-' + name;
      el.saySlots.appendChild(d);
      slots[name] = d;
    }
    return slots[name];
  }

  function caption(html) {
    view.caption = html || '';
    view.captionOff = false;
    renderCaption();
    renderSay();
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
    renderNotices();
  }

  function setHidden(hidden) {
    document.body.classList.toggle('ui-hidden', hidden ?? !document.body.classList.contains('ui-hidden'));
  }

  /** The key ? and Esc of the core: the list of keys is part of the sheet "About the data". */
  function help(show) {
    if (show === false) {
      view.menu = false;
      view.receipt = null;
      renderMenu();
      renderBar();
      renderSay();
    }
    about(show ?? !view.about);
  }

  return { sync, tick, card, slot, caption, toast, status, setHidden, help };
}
