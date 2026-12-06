// A clicked object: its sentence, its figures and their receipts.
// The card comes from the twin: {kicker, title, rows, note, source, lead?}. The rows are those of the
// card contract in twin/README.md. A card may bring its own sentence in `lead`.

import { esc } from './dom.js';
import { rowValue, flag, formatValue } from './receipts.js';
import { compare } from './statement.js';

const ROWS_SHOWN = 5; // rows of a card that show without a click

const figHTML = (S, r) => {
  const v = rowValue(S, r);
  return `<div class="o2-fig"><span>${esc(r.label)}</span><span class="o2-fig-v">${v.html}${v.flagText ? flag(v.flagText) : ''}</span></div>`;
};

/** The topic of an object, in the form that statement.html draws. */
export function topic(S, c) {
  const rows = (c.rows || []).filter(Boolean);
  const find = (label) => rows.find((r) => r.label === label);
  const used = new Set();
  let lead = c.lead ? esc(c.lead) : '';
  let cmp = '';
  // A district of the plan gets its sentence and its comparison from three of its rows,
  // until the plan module sets `lead` itself.
  const inPlan = find('Residents in the plan');
  const today = find('Residents here today');
  const movedIn = find('Residents moving in');
  if (!lead && inPlan && today && movedIn) {
    const a = rowValue(S, today, { unit: false });
    const b = rowValue(S, inPlan, { unit: false });
    const m = rowValue(S, movedIn, { unit: false });
    lead = `${b.html} residents live here in the plan. ${m.html} of them move in.`;
    cmp = compare(
      [
        { label: 'Today', value: a.raw, html: a.html, flag: a.flagText },
        { label: 'Plan', value: b.raw, html: b.html, flag: b.flagText, plan: true, active: true }
      ],
      typeof m.raw === 'number' ? `<span class="o2-delta is-static">+${esc(formatValue(m.raw))}</span><span class="o2-delta-words">residents move in</span>` : '',
      'var(--o2-ink-3)'
    );
    [inPlan, today, movedIn].forEach((r) => used.add(r));
  }
  const figures = rows.filter((r) => !used.has(r)).map((r) => figHTML(S, r));
  const shown = lead ? [] : figures.slice(0, ROWS_SHOWN);
  return { object: true, color: 'var(--o2-plan)', kicker: c.kicker || '', title: c.title || '', lead, cmp, shown, rest: figures.slice(shown.length), note: c.note || '', source: c.source || '' };
}
