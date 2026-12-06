// Helpers for entries of the number register. The rule for a backed number has one home,
// ../core/numbers.ts; this file passes it on to the surface and adds two helpers that only the
// surface needs. Entry: {id, value, unit, text, source, data_version, verified, call_id}.

export { receiptOf, externalUrl, formatValue, isBacked } from '../core/numbers.ts';

/** True when the register has the entry but it is not verified yet, or has no value yet. */
export function isUnverified(n) {
  return !!n && (n.verified === false || n.value == null);
}

/** One line on where a register entry comes from when it is not a single toolkit call. */
export function sourceText(n) {
  const s = n && n.source;
  if (s == null) return '';
  if (typeof s === 'string') return s;
  if (s.kind === 'external') return [s.title, s.url].filter(Boolean).join(' · ');
  if (s.kind === 'script') return [s.script, s.step].filter(Boolean).join(': ');
  if (s.kind === 'calc') return s.expr || 'calculation';
  if (s.kind === 'toolkit') return [s.tool, s.call_id].filter(Boolean).join(' ');
  return JSON.stringify(s);
}
