// Surface study for the Valencia twin (design study, not for merge).
// Three surfaces over captures of the world: ?o=1 floating cards, ?o=2 one bar, ?o=3 almost nothing.
// ?state=start|case|plan|detail|flight opens one of the five states, ?bg=light|photo picks the ground.
//
// Rules kept from the twin:
//   - no number is typed here. A number comes from data/numbers.json by its id, or from a
//     property of a data file (a plan district), and opens its receipt on click.
//   - a number without a verified registry entry shows "receipt missing" or "not verified yet".
//   - assumptions and data limits stay one click away ("About the data").

import { formatValue, receiptOf } from '../src/core/numbers.js';

const params = new URLSearchParams(location.search);
const O = ['1', '2', '3'].includes(params.get('o')) ? params.get('o') : '1';
const ROOT = new URL('../../', import.meta.url);
const HERE = new URL('./', import.meta.url);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// ---------------------------------------------------------------- data, read at run time
const getJson = (url) => fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null);
const [registry, logText, districts, tour, picked, legends] = await Promise.all([
  getJson(new URL('data/numbers.json', ROOT)),
  fetch(new URL('data/calllog.jsonl', ROOT)).then((r) => (r.ok ? r.text() : '')).catch(() => ''),
  getJson(new URL('plan/districts.geojson', ROOT)),
  getJson(new URL('twin/tour/tour.json', ROOT)),
  getJson(new URL('picked.json', HERE)), // the card the twin returned for the click in the scene "district"
  getJson(new URL('legends.json', HERE)) // the legend texts of the twin's modules, dumped from the running twin
]);

const numbers = new Map();
{
  const raw = registry && registry.numbers;
  const list = Array.isArray(raw) ? raw : raw && typeof raw === 'object' ? Object.entries(raw).map(([id, v]) => ({ id, ...v })) : [];
  for (const n of list) if (n && n.id != null) numbers.set(String(n.id), n);
}
const calllog = new Map();
for (const line of logText.split('\n')) {
  if (!line.trim()) continue;
  try {
    const r = JSON.parse(line);
    if (r && r.call_id) calllog.set(String(r.call_id), r);
  } catch (e) {
    /* a broken line is skipped */
  }
}
const districtById = new Map(((districts && districts.features) || []).map((f) => [f.properties && f.properties.id, f.properties]));

// ---------------------------------------------------------------- what the surface controls
// Labels, notes and keys are those of the twin's switches (twin/src/layers/hazards.js). The ids
// point into data/numbers.json.
const HAZARDS = [
  { id: 'river', key: '1', label: 'River flood', zone: 'river flood zone', note: '1 in 500 years', today: 'valencia.today.flood_river.residents_in_zone', plan: 'valencia.plan.flood_river.residents_in_zone' },
  { id: 'coast', key: '2', label: 'Coastal flood', zone: 'coastal flood zone', note: '1 in 1000 years on the sea level of 2100', today: 'valencia.today.flood_coast.residents_in_zone', plan: 'valencia.plan.flood_coast.residents_in_zone' },
  { id: 'fire', key: '3', label: 'Wildfire', zone: 'wildfire zone', note: 'wildland-urban interface or burned since 2017', today: 'valencia.today.wildfire.residents_in_zone', plan: 'valencia.plan.wildfire.residents_in_zone' },
  { id: 'heat', key: '4', label: 'Heat', zone: null, note: 'city-wide, 2041 to 2060', grain: 'valencia.limits.hot_days.grain_km' }
];
const LAYERS = [
  { id: 'network', key: '5', label: 'Living network', figure: 'valencia.network.crossings.count', unit: 'crossings' },
  { id: 'systems', key: '6', label: 'City systems', figure: 'valencia.shelters.all.sites', unit: 'shelters' }
];
const N = {
  population: 'valencia.city.population.residents',
  anyToday: 'valencia.today.any_zone.residents_about',
  anyPlan: 'valencia.plan.any_zone.residents',
  moves: 'valencia.plan.moves.residents',
  moveMean: 'valencia.plan.moves.mean_distance_m',
  freed: 'valencia.plan.freed_land.area_km2',
  districts: 'valencia.plan.districts.count'
};

const PRESETS = {
  start: { mode: 'today', on: [] },
  case: { mode: 'today', on: ['river'] },
  plan: { mode: 'plan', on: [] },
  detail: { mode: 'plan', on: [], select: (picked && picked.title) || null, receipt: 'first' },
  flight: { mode: 'today', on: ['coast'], flight: 'coast' }
};
const preset = PRESETS[params.get('state')] || PRESETS.start;
const view = {
  mode: preset.mode,
  on: [...preset.on],
  select: preset.select || null,
  flight: preset.flight || null,
  receipt: null, // { ids: [registry ids] } or { call, what }
  bg: params.get('bg') === 'photo' ? 'photo' : 'light',
  about: params.get('about') === '1',
  more: params.get('more') === '1',
  fold: params.get('fold') || null
};
if (preset.receipt === 'first' && view.select) {
  const p = districtById.get(view.select);
  if (p && p.receipt) view.receipt = { call: p.receipt, what: `Residents of ${p.id} in the plan, as read_sites echoes them` };
}

// ---------------------------------------------------------------- icons (one stroke weight)
const svg = (d, extra = '') => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${d}</svg>`;
const ICON = {
  river: svg('<path d="M3 8.5c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6S19.200 6.9 21 6.9"/><path d="M3 13.300c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/><path d="M3 18.100c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/>'),
  coast: svg('<path d="M3 17.500c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/><path d="M3 21c1.8 0 1.8-1.6 3.6-1.6S8.400 21 10.200 21s1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/><path d="M12 12V3.500"/><path d="M8.500 7 12 3.500 15.500 7"/>'),
  fire: svg('<path d="M12 3c.6 3.200 4.800 4.700 4.800 9.600a4.800 4.800 0 0 1-9.600 0c0-1.700.6-3 1.700-4.100.2 1.500.9 2.300 1.700 2.500C10.300 8.300 10.600 5.300 12 3Z"/>'),
  heat: svg('<circle cx="12" cy="12" r="3.600"/><path d="M12 3.200v2M12 18.800v2M3.200 12h2M18.800 12h2M5.800 5.800l1.400 1.400M16.800 16.800l1.400 1.400M5.800 18.200l1.400-1.400M16.800 7.200l1.400-1.400"/>'),
  aerial: svg('<rect x="3.500" y="4.500" width="17" height="15" rx="3"/><path d="m3.800 16.200 4.700-4.700 3.600 3.600 2.700-2.700 5.400 5.400"/><circle cx="15.600" cy="9" r="1.300"/>'),
  play: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M8 5.300v13.400a.8.8 0 0 0 1.200.7l10.600-6.700a.8.8 0 0 0 0-1.400L9.200 4.600A.8.8 0 0 0 8 5.300Z" fill="currentColor"/></svg>',
  pause: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="6.500" y="5" width="3.800" height="14" rx="1.200" fill="currentColor"/><rect x="13.700" y="5" width="3.800" height="14" rx="1.200" fill="currentColor"/></svg>',
  layers: svg('<path d="m12 3.500 8.500 4.600L12 12.700 3.500 8.100 12 3.500Z"/><path d="m3.500 12.200 8.500 4.600 8.500-4.600"/><path d="m3.500 16.200 8.500 4.600 8.500-4.600"/>'),
  info: svg('<circle cx="12" cy="12" r="8.800"/><path d="M12 11v5.500"/><path d="M12 7.600v.1"/>'),
  more: '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><circle cx="5.500" cy="12" r="1.700" fill="currentColor"/><circle cx="12" cy="12" r="1.700" fill="currentColor"/><circle cx="18.500" cy="12" r="1.700" fill="currentColor"/></svg>',
  close: svg('<path d="m6.500 6.500 11 11M17.500 6.500l-11 11"/>'),
  chevron: svg('<path d="m9.500 6 6 6-6 6"/>', 'width="16" height="16"'),
  check: svg('<path d="m5.500 12.500 4.200 4.200 8.800-9.400"/>', 'width="14" height="14" stroke-width="2.400"')
};

// ---------------------------------------------------------------- numbers and receipts
/** A number from the registry: a button that opens its receipt. Missing or unverified entries say so. */
function num(id, { tone = '' } = {}) {
  const n = numbers.get(id);
  if (!n) return `<span class="flag" title="${esc(id)} is not in data/numbers.json">receipt missing</span>`;
  const receipt = receiptOf(n);
  if (!receipt || n.value == null) return `<span class="flag" title="${esc(id)} is in the registry but not verified yet">not verified yet</span>`;
  const open = view.receipt && view.receipt.ids && view.receipt.ids.includes(id);
  return `<button class="num ${tone}${open ? ' open' : ''}" data-nums="${esc(id)}" title="Show the receipt">${esc(formatValue(n.value))}</button>`;
}
const value = (id) => {
  const n = numbers.get(id);
  return n && receiptOf(n) && typeof n.value === 'number' ? n.value : null;
};
/** A value read from a data file (a plan district). With a call id it opens that call, without one it says why. */
function fileNum(v, { receipt, status, what }) {
  const text = esc(formatValue(v));
  if (receipt) {
    const open = view.receipt && view.receipt.call === receipt && view.receipt.what === what;
    return `<button class="num${open ? ' open' : ''}" data-call="${esc(receipt)}" data-what="${esc(what)}" title="Show the receipt">${text}</button>`;
  }
  const open = view.receipt && view.receipt.none && view.receipt.what === what;
  return `<button class="num norec${open ? ' open' : ''}" data-none="${esc(status || 'no receipt')}" data-what="${esc(what || '')}" title="No receipt: ${esc(status || '')}">${text}</button>`;
}
/** The difference between two registry numbers. Its receipt lists both inputs. */
function delta(fromId, toId, words) {
  const a = value(fromId);
  const b = value(toId);
  if (a == null || b == null) return '';
  const d = b - a;
  const sign = d < 0 ? '−' : d > 0 ? '+' : '';
  return `<button class="delta" data-nums="${esc(fromId)},${esc(toId)}" title="Show both receipts">${sign}${esc(formatValue(Math.abs(d)))}</button><span class="delta-words">${esc(words)}</span>`;
}

function callHTML(callId) {
  const rec = calllog.get(String(callId));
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
  let body = '';
  if (r.ids) {
    body = r.ids
      .map((id) => {
        const n = numbers.get(id);
        if (!n) return '';
        return `<div class="rc-item"><div class="rc-what"><b>${esc(formatValue(n.value))}${n.unit && n.unit !== 'count' ? ' ' + esc(n.unit) : ''}</b> ${esc(n.text || '')}</div>${callHTML(receiptOf(n))}</div>`;
      })
      .join('');
  } else if (r.call) {
    body = `<div class="rc-item"><div class="rc-what">${esc(r.what || '')}</div>${callHTML(r.call)}</div>`;
  } else if (r.none) {
    return `<div class="receipt is-none" role="region" aria-label="No receipt"><div class="rc-title">No receipt<button class="x small" data-act="close-receipt" aria-label="Close">${ICON.close}</button></div><div class="rc-item"><div class="rc-what">${esc(r.what || '')}</div><div class="rc-call">${esc(r.none)}</div></div></div>`;
  }
  return `<div class="receipt" role="region" aria-label="Receipt"><div class="rc-title">${ICON.check}Receipt<button class="x small" data-act="close-receipt" aria-label="Close the receipt">${ICON.close}</button></div>${body}</div>`;
}

// ---------------------------------------------------------------- the topic: one statement for the current selection
function compare(rows, deltaHTML, color) {
  const max = Math.max(1, ...rows.map((r) => Math.abs(r.value) || 0));
  return `<div class="cmp" style="--c:${color || 'var(--ink-3)'}">${rows
    .map(
      (r) => `<div class="cmp-row${r.plan ? ' is-plan' : ''}${r.active ? ' is-active' : ''}"><span class="cmp-l">${esc(r.label)}</span><span class="cmp-bar"><i style="width:${((100 * (Math.abs(r.value) || 0)) / max).toFixed(2)}%"></i></span><span class="cmp-v">${r.html}${r.flag ? `<span class="flag">${esc(r.flag)}</span>` : ''}</span></div>`
    )
    .join('')}${deltaHTML ? `<div class="cmp-delta">${deltaHTML}</div>` : ''}</div>`;
}

function topic() {
  const plan = view.mode === 'plan';
  if (view.select && districtById.get(view.select)) return districtTopic(districtById.get(view.select));
  const on = HAZARDS.filter((h) => view.on.includes(h.id));
  if (on.length === 1) {
    const h = on[0];
    const color = `var(--hz-${h.id})`;
    if (!h.zone) {
      return {
        id: h.id, color, kicker: h.label, sub: h.note,
        lead: `The heat layer covers the whole city. Its cells are ${num(h.grain)} km wide.`,
        short: `<b>${esc(h.label)}</b><span>city-wide, cells of ${num(h.grain)} km</span>`
      };
    }
    return {
      id: h.id, color, kicker: h.label, sub: h.note,
      lead: plan
        ? `In the plan, ${num(h.plan, { tone: 'is-plan' })} residents live in the ${h.zone}. Today ${num(h.today)} do.`
        : `${num(h.today)} residents live in the ${h.zone} today.`,
      cmp: compare(
        [
          { label: 'Today', value: value(h.today), html: num(h.today), active: !plan },
          { label: 'Plan', value: value(h.plan), html: num(h.plan), plan: true, active: plan }
        ],
        delta(h.today, h.plan, 'residents in the zone with the plan'),
        color
      ),
      short: `<b>${esc(h.label)}</b><span>${num(h.today)} residents in the zone today</span><span class="is-plan">${num(h.plan)} in the plan</span>`
    };
  }
  if (on.length > 1 || plan) {
    return {
      id: plan ? 'plan' : 'zones', color: 'var(--ink-3)', kicker: plan ? 'Plan' : 'All counted zones', sub: '',
      lead: plan
        ? `In the plan, ${num(N.anyPlan, { tone: 'is-plan' })} residents live in a hazard zone. Today about ${num(N.anyToday)} do.`
        : `About ${num(N.anyToday)} residents live in at least one counted hazard zone today.`,
      cmp: compare(
        [
          { label: 'Today', value: value(N.anyToday), html: num(N.anyToday), active: !plan },
          { label: 'Plan', value: value(N.anyPlan), html: num(N.anyPlan), plan: true, active: plan }
        ],
        delta(N.anyToday, N.anyPlan, 'residents in a hazard zone with the plan')
      ),
      lines: plan ? [`${num(N.moves)} residents move, ${num(N.moveMean)} m on average.`] : [],
      figures: plan
        ? [
            { label: 'Land freed from homes', html: `${num(N.freed)} km²` },
            { label: 'Housing districts', html: num(N.districts) },
            { label: 'Residents housed', html: num('valencia.plan.population.residents') }
          ]
        : [],
      short: plan
        ? `<b>Plan</b><span class="is-plan">${num(N.anyPlan)} residents in a hazard zone</span><span>about ${num(N.anyToday)} today</span>`
        : `<b>All zones</b><span>about ${num(N.anyToday)} residents in a counted zone today</span>`
    };
  }
  const share = value(N.anyToday) != null && value(N.population) ? (100 * value(N.anyToday)) / value(N.population) : null;
  return {
    id: 'city', color: 'var(--ink-3)', kicker: 'Valencia', sub: '',
    lead: `Valencia has ${num(N.population)} residents. About ${num(N.anyToday)} of them live in a hazard zone today.`,
    share,
    short: ''
  };
}

function districtTopic(p) {
  const receipt = p.receipt || null;
  const confirmed = !!(p.verified && receipt);
  const computedWhy = 'This value comes from scripts/build_plan.py and the 100 m grid. No toolkit call returns it, so it has no receipt.';
  const computed = { status: computedWhy, what: `Computed by the plan for ${p.id}` };
  const read = (what) => ({ receipt: confirmed ? receipt : null, status: 'not verified yet', what });
  const row = (label, v, unit, src) => (v == null ? null : { label, html: `${fileNum(v, src)}${unit ? ' ' + unit : ''}`, flag: src.receipt ? '' : src === computed ? 'computed by the plan' : 'not verified yet' });
  return {
    id: 'district', color: 'var(--plan)', kicker: `Housing district ${p.id}`, sub: '',
    badge: confirmed ? { ok: true, text: 'checked with read_sites' } : { ok: false, text: 'not verified yet' },
    lead: `${fileNum(p.residents, read(`Residents of ${p.id} in the plan, as read_sites echoes them`))} residents live here in the plan. ${fileNum(p.residents_moved_in, computed)} of them move in.`,
    cmp: compare(
      [
        { label: 'Today', value: p.residents_today, html: fileNum(p.residents_today, computed), flag: 'computed by the plan' },
        { label: 'Plan', value: p.residents, html: fileNum(p.residents, read(`Residents of ${p.id} in the plan, as read_sites echoes them`)), plan: true, active: true }
      ],
      p.residents_moved_in != null ? `<span class="delta is-static">+${esc(formatValue(p.residents_moved_in))}</span><span class="delta-words">residents move in</span>` : '',
      'var(--ink-3)'
    ),
    figures: [
      row('Built footprint, unchanged', p.built_m2, 'm²', read(`Built footprint of ${p.id}, as read_sites echoes it`)),
      row('Area read by read_sites', p.area_m2_read_sites, 'm²', read(`Area of ${p.id}, as read_sites measures it`)),
      row('Density on that area', p.density_per_ha_read_sites, 'residents per ha', read(`Density of ${p.id} on the area read by read_sites`)),
      row('Area of the grid cells', p.area_m2, 'm²', computed),
      row('Density on the grid cells', p.density_per_ha, 'residents per ha', computed)
    ].filter(Boolean),
    note: picked && picked.title === p.id ? picked.note : '',
    source: 'plan/districts.geojson',
    short: `<b>${esc(p.id)}</b><span>${fileNum(p.residents, read(`Residents of ${p.id} in the plan, as read_sites echoes them`))} residents in the plan</span>`
  };
}

// ---------------------------------------------------------------- the flight (texts and times from twin/tour/tour.json)
function flightInfo() {
  const scenes = (tour && tour.scenes) || [];
  const i = scenes.findIndex((s) => s.id === view.flight);
  if (i < 0) return null;
  const s = scenes[i];
  const total = scenes.reduce((a, x) => a + x.duration_s, 0);
  const at = scenes.slice(0, i).reduce((a, x) => a + x.duration_s, 0) + s.duration_s / 2;
  const clock = (t) => `${Math.floor(Math.round(t) / 60)}:${String(Math.round(t) % 60).padStart(2, '0')}`;
  const receipts = new Set();
  const fill = (text) =>
    esc(text || '').replace(/\{\{\s*([^}]+?)\s*\}\}/g, (m, key) => {
      if (key.startsWith('control:')) {
        const h = HAZARDS.find((x) => x.id === key.slice(8).split('.')[0]);
        return h ? esc(h.note) : '<span class="flag">label missing</span>';
      }
      const n = numbers.get(key);
      if (n && receiptOf(n)) receipts.add(receiptOf(n));
      return num(key);
    });
  return { scenes, index: i, title: s.title || s.id, caption: fill(s.caption), sub: fill(s.sub), receipts: [...receipts], now: clock(at), total: clock(total), share: at / total, sceneShare: 0.5 };
}

const totalClock = () => {
  const total = ((tour && tour.scenes) || []).reduce((a, x) => a + x.duration_s, 0);
  return total ? `${Math.floor(total / 60)}:${String(Math.round(total % 60)).padStart(2, '0')}` : '';
};

// ---------------------------------------------------------------- shared pieces
const seg = () => `<div class="seg" role="group" aria-label="Today or plan">
  <button data-act="mode" data-mode="today" aria-pressed="${view.mode === 'today'}" title="Today (P)">Today</button>
  <button data-act="mode" data-mode="plan" aria-pressed="${view.mode === 'plan'}" title="Plan (P)">Plan</button>
</div>`;

function foldsHTML(t) {
  const items = [];
  if (t.figures && t.figures.length) items.push({ id: 'figures', label: `All figures (${t.figures.length})` });
  if (t.note) items.push({ id: 'note', label: 'How this was checked' });
  items.push({ id: 'about', label: 'Assumptions and data limits' });
  const open = view.fold;
  let body = '';
  if (open === 'figures') body = `<div class="rows">${t.figures.map((r) => `<div class="row"><span>${esc(r.label)}</span><span class="row-v">${r.html}${r.flag ? `<span class="flag">${esc(r.flag)}</span>` : ''}</span></div>`).join('')}</div>`;
  if (open === 'note') body = `<p class="note">${esc(t.note)}</p>${t.source ? `<p class="note">Source: ${esc(t.source)}</p>` : ''}`;
  return `<div class="folds">${items
    .map((x) => `<button class="fold${open === x.id ? ' open' : ''}" data-act="${x.id === 'about' ? 'about' : 'fold'}" data-fold="${x.id}">${esc(x.label)}${ICON.chevron}</button>`)
    .join('')}</div>${body}`;
}

function topicBody(t, { lines = true } = {}) {
  return `<p class="lead">${t.lead}</p>
    ${t.share != null ? `<div class="share" title="Share of the residents who live in a hazard zone today"><i style="width:${t.share.toFixed(2)}%"></i></div>` : ''}
    ${t.cmp || ''}
    ${lines && t.lines && t.lines.length ? t.lines.map((l) => `<p class="line">${l}</p>`).join('') : ''}`;
}

function aboutHTML() {
  const blocks = (legends && legends.blocks) || [];
  const keys = [
    ['1 2 3 4', 'River flood, coastal flood, wildfire, heat on or off'], ['0', 'All worst cases on or off'], ['5 6', 'Living network, city systems'],
    ['P', 'Today or plan'], ['A', 'Map or aerial photo'], ['Space', 'Flight: play or pause'], ['← →', 'Flight: previous or next scene'], ['R', 'Flight: back to the first scene'],
    ['I', 'About the data'], ['Esc', 'Close']
  ];
  return `<div class="scrim" data-act="about"></div>
  <section class="about material" role="dialog" aria-label="About the data">
    <header><h2>About the data</h2><button class="x" data-act="about" aria-label="Close">${ICON.close}</button></header>
    <div class="about-body">
      <div class="about-col">
        <h3>Assumptions and data limits</h3>
        ${blocks.length ? blocks.map((b) => `<p><b>${esc(b.title)}</b> ${esc(b.text).replace(/\n/g, '<br>')}</p>`).join('') : '<p>The legend texts are read from legends.json, which is missing.</p>'}
      </div>
      <div class="about-col narrow">
        <h3>Keys</h3>
        ${keys.map(([k, d]) => `<div class="key-row"><kbd>${esc(k)}</kbd><span>${esc(d)}</span></div>`).join('')}
        <h3>Receipts</h3>
        <p>Every number comes from data/numbers.json. A click on a number shows the logged toolkit call behind it. A number without a verified entry shows “receipt missing”.</p>
        <p>${numbers.size ? `${esc(formatValue(numbers.size))} numbers are in the registry of this checkout.` : 'data/numbers.json is missing in this checkout.'}</p>
      </div>
    </div>
  </section>`;
}

function moreHTML() {
  return `<div class="more material" role="menu">
    ${LAYERS.map((l) => `<div class="more-row"><button class="more-l" data-act="layer" data-id="${l.id}" title="${esc(l.label)} (${l.key})">${esc(l.label)}</button><span class="more-v">${num(l.figure)} ${esc(l.unit)}</span></div>`).join('')}
    <div class="more-row"><button class="more-l" data-act="all" title="All worst cases (0)">All worst cases</button></div>
    <div class="more-row"><button class="more-l" data-act="about" title="About the data (I)">About the data</button></div>
  </div>`;
}

function captionHTML(f, cls) {
  const small = [f.sub, ...f.receipts.map((r) => `receipt ${esc(r)}`)].filter(Boolean).join(' · ');
  return `<div class="caption ${cls}"><p>${f.caption}</p>${small ? `<small>${small}</small>` : ''}</div>`;
}

const aerialThumb = () => new URL(`bg/world-start-${view.bg === 'photo' ? 'light' : 'photo'}-1440.png`, HERE).href;

// ---------------------------------------------------------------- O1: floating cards, details in a sheet from below
function renderO1(t, f) {
  if (f) {
    return `${captionHTML(f, 'material')}
      <div class="player material"><button class="round" data-act="flight" title="Pause (Space)">${ICON.pause}</button><span class="player-title">${esc(f.title)}</span><span class="player-time">${f.now} / ${f.total}</span><span class="player-bar"><i style="width:${(100 * f.share).toFixed(1)}%"></i></span></div>`;
  }
  const plan = view.mode === 'plan';
  const row = (h) => {
    const on = view.on.includes(h.id);
    let right = `<span class="o1-note">city-wide</span>`;
    if (h.zone) right = plan ? `<span class="o1-was">${num(h.today)}</span><span class="o1-now is-plan">${num(h.plan)}</span>` : `<span class="o1-now">${num(h.today)}</span>`;
    return `<div class="o1-row${on ? ' on' : ''}" style="--c:var(--hz-${h.id})"><button class="o1-toggle" data-act="hazard" data-id="${h.id}" aria-pressed="${on}" title="${esc(h.label)}: ${esc(h.note)} (${h.key})"><span class="o1-ico">${ICON[h.id]}</span><span class="o1-lbl">${esc(h.label)}</span></button><span class="o1-val">${right}</span></div>`;
  };
  const sheetOpen = t.id !== 'city' || view.receipt;
  return `<section class="o1-card material">
      <header><h1>Valencia</h1><p>${num(N.population)} residents</p></header>
      ${seg()}
      <div class="o1-cap"><span>Worst cases</span><span>Residents in zone</span></div>
      <div class="o1-list">${HAZARDS.map(row).join('')}</div>
      <div class="o1-sum"><span>In at least one zone</span><span class="o1-val">${plan ? `<span class="o1-was">${num(N.anyToday)}</span><span class="o1-now is-plan">${num(N.anyPlan)}</span>` : `<span class="o1-about">about</span><span class="o1-now">${num(N.anyToday)}</span>`}</span></div>
    </section>
    <div class="o1-tools material">
      <button class="tool" data-act="more" title="Layers">${ICON.layers}</button>
      <button class="tool" data-act="about" title="About the data (I)">${ICON.info}</button>
    </div>
    ${view.more ? moreHTML() : ''}
    <div class="o1-left">
      <button class="o1-aerial" data-act="aerial" title="Map or aerial photo (A)" style="background-image:url('${aerialThumb()}')"><span>${view.bg === 'photo' ? 'Map' : 'Aerial'}</span></button>
      <button class="o1-fly material" data-act="flight" title="Start the flight (Space)">${ICON.play}<span>Flight</span><span class="dim">${totalClock()}</span></button>
    </div>
    ${sheetOpen ? `<section class="sheet material${view.select ? ' tall' : ''}" style="--c:${t.color}">
      <div class="grab"></div>
      <header><div class="kicker"><span class="dot"></span><b>${esc(t.kicker)}</b>${t.sub ? `<span>${esc(t.sub)}</span>` : ''}${t.badge ? `<span class="badge${t.badge.ok ? ' ok' : ''}">${t.badge.ok ? ICON.check : ''}${esc(t.badge.text)}</span>` : ''}</div><button class="x" data-act="close" aria-label="Close" title="Close (Esc)">${ICON.close}</button></header>
      ${topicBody(t)}
      ${receiptHTML()}
      ${foldsHTML(t)}
    </section>` : ''}`;
}

// ---------------------------------------------------------------- O2: one bar, one statement
function renderO2(t, f) {
  if (f) {
    return `${captionHTML(f, 'material big')}
      <nav class="o2-bar material is-player"><button class="round" data-act="flight" title="Pause (Space)">${ICON.pause}</button><span class="scenes">${f.scenes
        .map((s, i) => `<i class="${i < f.index ? 'done' : i === f.index ? 'now' : ''}" style="flex:${s.duration_s}"></i>`)
        .join('')}</span><span class="player-time">${f.now} / ${f.total}</span></nav>`;
  }
  const chip = (h) => {
    const on = view.on.includes(h.id);
    return `<button class="chip${on ? ' on' : ''}" style="--c:var(--hz-${h.id})" data-act="hazard" data-id="${h.id}" aria-pressed="${on}" title="${esc(h.label)}: ${esc(h.note)} (${h.key})">${ICON[h.id]}<span>${esc(h.label)}</span></button>`;
  };
  const detail = !!view.select || !!view.receipt;
  return `<section class="o2-say material${detail ? ' has-detail' : ''}" style="--c:${t.color}">
      ${t.id !== 'city' ? `<div class="kicker"><span class="dot"></span><b>${esc(t.kicker)}</b>${t.sub ? `<span>${esc(t.sub)}</span>` : ''}${t.badge ? `<span class="badge${t.badge.ok ? ' ok' : ''}">${t.badge.ok ? ICON.check : ''}${esc(t.badge.text)}</span>` : ''}${view.select ? `<button class="x" data-act="close" aria-label="Close" title="Close (Esc)">${ICON.close}</button>` : ''}</div>` : ''}
      ${topicBody(t)}
      ${receiptHTML()}
      ${t.id !== 'city' ? foldsHTML(t) : ''}
    </section>
    <nav class="o2-bar material">
      <div class="chips">${HAZARDS.map(chip).join('')}</div>
      <span class="sep"></span>
      ${seg()}
      <span class="sep"></span>
      <button class="chip${view.bg === 'photo' ? ' on' : ''}" style="--c:var(--accent)" data-act="aerial" aria-pressed="${view.bg === 'photo'}" title="Map or aerial photo (A)">${ICON.aerial}<span>Aerial</span></button>
      <button class="chip primary" data-act="flight" title="Start the flight (Space)">${ICON.play}<span>Flight</span></button>
      <button class="chip icon" data-act="more" title="Layers and data" aria-label="Layers and data">${ICON.more}</button>
    </nav>
    ${view.more ? moreHTML() : ''}`;
}

// ---------------------------------------------------------------- O3: almost nothing
function renderO3(t, f) {
  if (f) {
    return `<div class="o3-scrim"></div>${captionHTML(f, 'film')}<div class="o3-progress"><i style="width:${(100 * f.share).toFixed(1)}%"></i></div>`;
  }
  const dot = (h) => {
    const on = view.on.includes(h.id);
    return `<button class="dock-btn${on ? ' on' : ''}" style="--c:var(--hz-${h.id})" data-act="hazard" data-id="${h.id}" aria-pressed="${on}" aria-label="${esc(h.label)}" title="${esc(h.label)}: ${esc(h.note)} (${h.key})">${ICON[h.id]}</button>`;
  };
  const plan = view.mode === 'plan';
  return `${t.short && !view.select ? `<div class="o3-line material" style="--c:${t.color}"><span class="dot"></span>${t.short}</div>` : ''}
    ${!view.select && view.receipt ? `<section class="o3-pop material">${receiptHTML()}</section>` : ''}
    <nav class="o3-dock material">
      ${HAZARDS.map(dot).join('')}
      <span class="sep"></span>
      <button class="switch${plan ? ' on' : ''}" data-act="mode" data-mode="${plan ? 'today' : 'plan'}" role="switch" aria-checked="${plan}" title="Today or plan (P)"><i></i><span>Plan</span></button>
      <span class="sep"></span>
      <button class="dock-btn${view.bg === 'photo' ? ' on' : ''}" style="--c:var(--accent)" data-act="aerial" aria-label="Aerial photo" title="Map or aerial photo (A)">${ICON.aerial}</button>
      <button class="dock-btn" data-act="flight" aria-label="Start the flight" title="Start the flight (Space)">${ICON.play}</button>
      <button class="dock-btn" data-act="more" aria-label="Layers and data" title="Layers and data">${ICON.more}</button>
    </nav>
    ${view.more ? moreHTML() : ''}
    ${view.select ? `<section class="o3-callout material" style="--c:${t.color}">
      <span class="pointer"></span>
      <header><div class="kicker"><span class="dot"></span><b>${esc(t.kicker)}</b>${t.badge ? `<span class="badge${t.badge.ok ? ' ok' : ''}">${t.badge.ok ? ICON.check : ''}${esc(t.badge.text)}</span>` : ''}</div><button class="x" data-act="close" aria-label="Close" title="Close (Esc)">${ICON.close}</button></header>
      ${topicBody(t)}
      ${receiptHTML()}
      ${foldsHTML(t)}
    </section>` : ''}`;
}

// ---------------------------------------------------------------- render
const ui = document.getElementById('ui');
const world = document.getElementById('world');
const attribution = document.getElementById('attribution');

function worldState() {
  if (view.flight) return 'flight';
  if (view.select) return 'detail';
  if (view.on.length) return 'case';
  return view.mode === 'plan' ? 'plan' : 'start';
}

function render() {
  const t = topic();
  const f = view.flight ? flightInfo() : null;
  document.body.dataset.o = O;
  document.body.dataset.bg = view.bg;
  document.body.dataset.state = worldState();
  const size = window.innerWidth >= 1700 ? 1920 : 1440;
  const src = new URL(`bg/world-${worldState()}-${view.bg}-${size}.png`, HERE).href;
  if (world.src !== src) world.src = src;
  ui.innerHTML = (O === '1' ? renderO1 : O === '2' ? renderO2 : renderO3)(t, f) + (view.about ? aboutHTML() : '');
  attribution.textContent = view.bg === 'photo' ? 'Obra derivada de PNOA 2024 CC-BY 4.0 scne.es' : '';
}

// ---------------------------------------------------------------- input: mouse and the twin's keys
function act(name, data = {}) {
  if (name === 'hazard') {
    view.on = view.on.includes(data.id) ? view.on.filter((x) => x !== data.id) : [...view.on, data.id];
    view.receipt = null;
  } else if (name === 'all') {
    view.on = view.on.length === HAZARDS.length ? [] : HAZARDS.map((h) => h.id);
    view.more = false;
  } else if (name === 'mode') {
    view.mode = data.mode || (view.mode === 'plan' ? 'today' : 'plan');
    view.receipt = null;
  } else if (name === 'aerial') view.bg = view.bg === 'photo' ? 'light' : 'photo';
  else if (name === 'flight') view.flight = view.flight ? null : 'coast';
  else if (name === 'about') (view.about = !view.about), (view.more = false);
  else if (name === 'more') view.more = !view.more;
  else if (name === 'fold') view.fold = view.fold === data.fold ? null : data.fold;
  else if (name === 'close-receipt') view.receipt = null;
  else if (name === 'close') {
    if (view.about) view.about = false;
    else if (view.receipt && !view.select) view.receipt = null;
    else if (view.select) (view.select = null), (view.receipt = null);
    else if (view.flight) view.flight = null;
    else (view.on = []), (view.receipt = null);
  }
  render();
}

ui.addEventListener('click', (e) => {
  const n = e.target.closest('[data-nums]');
  if (n) {
    const ids = n.dataset.nums.split(',');
    const same = view.receipt && view.receipt.ids && view.receipt.ids.join() === ids.join();
    view.receipt = same ? null : { ids };
    return render();
  }
  const z = e.target.closest('[data-none]');
  if (z) {
    const same = view.receipt && view.receipt.none && view.receipt.what === z.dataset.what;
    view.receipt = same ? null : { none: z.dataset.none, what: z.dataset.what };
    return render();
  }
  const c = e.target.closest('[data-call]');
  if (c) {
    const same = view.receipt && view.receipt.call === c.dataset.call && view.receipt.what === c.dataset.what;
    view.receipt = same ? null : { call: c.dataset.call, what: c.dataset.what };
    return render();
  }
  const b = e.target.closest('[data-act]');
  if (b) act(b.dataset.act, b.dataset);
});

window.addEventListener('keydown', (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key.toLowerCase();
  const h = HAZARDS.find((x) => x.key === k);
  if (h) return act('hazard', { id: h.id });
  if (k === '0') return act('all');
  if (k === 'p') return act('mode');
  if (k === 'a') return act('aerial');
  if (k === 'i' || k === '?') return act('about');
  if (k === ' ') return e.preventDefault(), act('flight');
  if (k === 'escape') return act('close');
});

world.addEventListener('load', () => requestAnimationFrame(() => requestAnimationFrame(() => (document.body.dataset.ready = '1'))));
world.addEventListener('error', () => (document.body.dataset.ready = '1'));
render();
window.study = { view, render, act, topic, numbers, calllog };
