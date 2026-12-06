// A clicked object: its sentence, its figures and their receipts.
// The card comes from the twin: {kicker, title, rows, note, source}, the card contract of twin/README.md,
// and two optional members:
//   lead     the sentence of the object: a string, or a list of strings and pointers at rows
//            ({row: label, unit: true|false}). A pointer becomes the value of that row, as a number
//            that opens its receipt.
//   compare  {rows: [{label, row, plan}], delta: {row, sign, words}}: two bars from two rows, and the
//            difference as a chip.
// Without `lead` the object shows its title and its first rows.

import { esc } from './dom.js';
import { rowValue, flag, formatValue } from './receipts.js';
import { compare } from './statement.js';

const ROWS_SHOWN = 5; // rows of a card that show without a click when it has no sentence

const figHTML = (S, r) => {
  const v = rowValue(S, r);
  return `<div class="o2-fig"><span>${esc(r.label)}</span><span class="o2-fig-v">${v.html}${v.flagText ? flag(v.flagText) : ''}</span></div>`;
};

/** The topic of an object, in the form that statement.html draws. */
export function topic(S, c) {
  const rows = (c.rows || []).filter(Boolean);
  const byLabel = (label) => rows.find((r) => r.label === label);
  const part = (p) => {
    if (typeof p === 'string') return esc(p);
    const r = p && byLabel(p.row);
    if (!r) return '';
    const v = rowValue(S, r, { unit: !!p.unit });
    return v.html;
  };
  const lead = Array.isArray(c.lead) ? c.lead.map(part).join('') : c.lead ? esc(c.lead) : '';

  let cmp = '';
  if (c.compare && Array.isArray(c.compare.rows)) {
    const bars = c.compare.rows
      .map((b) => {
        const r = byLabel(b.row);
        if (!r) return null;
        const v = rowValue(S, r, { unit: false });
        return { label: b.label, value: typeof v.raw === 'number' ? v.raw : 0, html: v.html, flag: v.flagText, plan: !!b.plan, active: !!b.plan };
      })
      .filter(Boolean);
    const d = c.compare.delta && byLabel(c.compare.delta.row);
    const dv = d ? rowValue(S, d, { unit: false }) : null;
    const chip = dv && typeof dv.raw === 'number' ? `<span class="o2-delta is-static">${esc(c.compare.delta.sign || '')}${esc(formatValue(dv.raw))}</span><span class="o2-delta-words">${esc(c.compare.delta.words || '')}</span>` : '';
    if (bars.length === c.compare.rows.length) cmp = compare(bars, chip, 'var(--o2-ink-3)');
  }

  // With a sentence, every row sits behind "All figures". Without one, the first rows show.
  const figures = rows.map((r) => figHTML(S, r));
  const shown = lead ? [] : figures.slice(0, ROWS_SHOWN);
  return { object: true, color: 'var(--o2-plan)', kicker: c.kicker || '', title: c.title || '', lead, cmp, shown, rest: figures.slice(shown.length), note: c.note || '', source: c.source || '' };
}
