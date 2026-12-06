// Numbers and their receipts.
// A number comes from the number register by its id, or from a row of an object's card.
// A verified number carries a check and is a button that opens its receipt: the logged toolkit call
// behind it. A number without a verified receipt shows as plain text with no mark, and a register id
// that is missing or has no value shows "–".

import { esc, ICON } from './dom.js';
import { formatValue, receiptOf, isUnverified, sourceText, externalUrl } from './registry.js';

export { formatValue };
const calls = new Map(); // call id -> logged call, or null when the log has none

export const flag = (text, title = '') => `<span class="o2-flag"${title ? ` title="${esc(title)}"` : ''}>${esc(text)}</span>`;
export const unitHTML = (unit) => (unit && unit !== 'count' ? ` <span class="o2-unit">${esc(unit)}</span>` : '');
const isOpen = (S, r) => !!S.view.receipt && JSON.stringify(S.view.receipt) === JSON.stringify(r);

/** The mark of a verified number: a check that says a logged call stands behind it. */
export const OK = `<span class="o2-ok" aria-label="verified">${ICON.check}</span>`;
/** A number without a verified receipt shows as plain text, without any mark (Elias, 6 December 2026). */
const plain = (text, tone = '') => `<span class="o2-num is-plain ${tone}">${text}</span>`;

/** A number from the registry: verified, a button with a check that opens its receipt; else plain text. */
export function num(S, id, tone = '') {
  const n = S.host.numbers.get(id);
  if (!n || n.value == null) return plain('–', tone);
  const text = esc(formatValue(n.value));
  if (isUnverified(n) || (!receiptOf(n) && !externalUrl(n))) return plain(text, tone);
  return `<button class="o2-num ${tone}${isOpen(S, { ids: [id] }) ? ' open' : ''}" data-nums="${esc(id)}" title="Verified: show the receipt">${text}${OK}</button>`;
}

/** The value of a verified registry number, else null. */
export function value(S, id) {
  const n = S.host.numbers.get(id);
  return n && !isUnverified(n) && typeof n.value === 'number' ? n.value : null;
}

/** The difference between two registry numbers. Its receipt lists both inputs. */
export function delta(S, fromId, toId, words) {
  const a = value(S, fromId);
  const b = value(S, toId);
  if (a == null || b == null) return '';
  const d = b - a;
  const sign = d < 0 ? '−' : d > 0 ? '+' : '';
  return `<button class="o2-delta" data-nums="${esc(fromId)},${esc(toId)}" title="Show both receipts">${sign}${esc(formatValue(Math.abs(d)))}</button><span class="o2-delta-words">${esc(words)}</span>`;
}

/**
 * The value of a row of a card: {html, raw, flagText}.
 * Row: {label, number} takes value, unit and receipt from the registry; {label, value, unit, receipt, status}
 * carries its own. receipt: a call id opens that call, null says "no receipt yet", undefined is a plain fact.
 */
export function rowValue(S, row, { unit = true } = {}) {
  if (row.number) {
    const n = S.host.numbers.get(row.number);
    if (!n || n.value == null) return { html: '', raw: null };
    return { html: num(S, row.number) + (unit ? unitHTML(row.unit ?? n.unit) : ''), raw: n.value };
  }
  const text = esc(formatValue(row.value));
  const u = unit ? unitHTML(row.unit) : '';
  // A row with a call id is verified: it carries the check and opens that call. Every other row is plain text.
  if (row.receipt && !row.status) {
    const r = { call: String(row.receipt), what: row.label };
    return { html: `<button class="o2-num${isOpen(S, r) ? ' open' : ''}" data-call="${esc(r.call)}" data-what="${esc(r.what)}" title="Verified: show the receipt">${text}${OK}</button>${u}`, raw: row.value };
  }
  return { html: `${text}${u}`, raw: row.value };
}

export function callHTML(callId) {
  if (!calls.has(callId)) return `<div class="o2-rc-call">call_id ${esc(callId)} · reading the call</div>`;
  const rec = calls.get(callId);
  // The call log of the repository is data/calllog.jsonl. The host may know less than the log holds.
  if (!rec) return `<div class="o2-rc-call">call_id ${esc(callId)} · data/calllog.jsonl<br>The host has no details of this call.</div>`;
  const when = String(rec.ts_utc || '').replace('T', ' ').slice(0, 16);
  const args = Object.entries(rec.args || {})
    .map(([k, v]) => `${k} ${typeof v === 'object' ? JSON.stringify(v) : v}`)
    .join(' · ');
  const summary = rec.response && rec.response.summary ? String(rec.response.summary) : '';
  return `<div class="o2-rc-call">
    <div class="o2-rc-head"><b>${esc(rec.tool)}</b><span>data ${esc(rec.data_version || '?')}</span>${when ? `<span>${esc(when)} UTC</span>` : ''}</div>
    ${summary ? `<div>Answer: ${esc(summary)}</div>` : ''}
    ${args ? `<div>Arguments: ${esc(args)}</div>` : ''}
    <div>call_id ${esc(callId)} · data/calllog.jsonl</div>
  </div>`;
}

/** The open receipt as HTML, or nothing. */
export function receiptHTML(S) {
  const r = S.view.receipt;
  if (!r) return '';
  const close = `<button class="o2-x small" data-act="close-receipt" aria-label="Close the receipt">${ICON.close}</button>`;
  if (r.none) {
    const note = S.view.object && S.view.object.note ? ` ${S.view.object.note}` : '';
    return `<div class="o2-rcpt is-none" role="region" aria-label="No receipt"><div class="o2-rc-title">No receipt${close}</div><div class="o2-rc-item"><div class="o2-rc-what">${esc(r.what || '')}</div><div class="o2-rc-call">This value is marked “${esc(r.none)}”.${esc(note)}</div></div></div>`;
  }
  let body = '';
  if (r.ids) {
    body = r.ids
      .map((id) => {
        const n = S.host.numbers.get(id);
        if (!n) return '';
        const call = receiptOf(n);
        const link = externalUrl(n);
        const origin = n.source && typeof n.source === 'object' && (n.source.kind === 'script' || n.source.kind === 'calc') ? sourceText(n) : '';
        // where in the answer of the call the value stands
        const at = n.source && typeof n.source === 'object' && n.source.kind === 'toolkit' && n.source.path ? String(n.source.path) : '';
        return `<div class="o2-rc-item"><div class="o2-rc-what"><b>${esc(formatValue(n.value))}${n.unit && n.unit !== 'count' ? ' ' + esc(n.unit) : ''}</b> ${esc(n.text || '')}</div>
          ${origin ? `<div class="o2-rc-call">Computed by ${esc(origin)}</div>` : ''}
          ${at ? `<div class="o2-rc-call">Read from the answer at ${esc(at)}</div>` : ''}
          ${call ? callHTML(call) : link ? `<div class="o2-rc-call">External source: <a href="${esc(link)}" target="_blank" rel="noopener">${esc(sourceText(n) || link)}</a></div>` : ''}</div>`;
      })
      .join('');
  } else if (r.call) {
    body = `<div class="o2-rc-item"><div class="o2-rc-what">${esc(r.what || '')}</div>${callHTML(r.call)}</div>`;
  }
  return `<div class="o2-rcpt" role="region" aria-label="Receipt"><div class="o2-rc-title">${ICON.check}Receipt${close}</div>${body}</div>`;
}

/** Load the logged calls `ids` that are not loaded yet, then call `done` once each answer is in. */
export function loadCalls(S, ids, done) {
  for (const id of ids) {
    if (calls.has(id)) continue;
    Promise.resolve(S.host.receipt(id))
      .then((rec) => calls.set(id, rec || null), () => calls.set(id, null))
      .then(done);
  }
}

/** Open the receipt r, or close it when it is open. r: {ids: [registry ids]} | {call, what} | {none, what}. */
export function openReceipt(S, r) {
  S.view.receipt = isOpen(S, r) ? null : r;
  const ids = !S.view.receipt ? [] : r.call ? [r.call] : (r.ids || []).map((id) => receiptOf(S.host.numbers.get(id))).filter(Boolean);
  loadCalls(S, ids, () => S.renderSay());
  S.renderSay();
}

/** Clicks on numbers and on the receipt. Returns true when it handled the click. */
export function click(S, e) {
  const n = e.target.closest('[data-nums]');
  if (n) return openReceipt(S, { ids: n.dataset.nums.split(',') }), true;
  const c = e.target.closest('[data-call]');
  if (c) return openReceipt(S, { call: c.dataset.call, what: c.dataset.what }), true;
  const z = e.target.closest('[data-none]');
  if (z) return openReceipt(S, { none: z.dataset.none, what: z.dataset.what }), true;
  if (e.target.closest('[data-act="close-receipt"]')) return (S.view.receipt = null), S.renderSay(), true;
  return false;
}
