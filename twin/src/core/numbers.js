// The number registry: data/numbers.json, built by scripts/register.py from data/numbers.d/.
// Entry: {id, value, unit, text, source, data_version, verified, call_id}.
// The twin shows no number that is typed into code. A number comes from the
// registry by id, or from a property of a data file (for example a plan district),
// and is shown together with its receipt. A missing id shows "receipt missing".

import { SOURCES } from './sources.js';

export async function createNumbers(io, path = SOURCES.numbers.path) {
  const raw = await io.optionalJson(path, null);
  const map = new Map();
  let list = [];
  if (Array.isArray(raw)) list = raw;
  else if (raw && Array.isArray(raw.numbers)) list = raw.numbers;
  else if (raw && typeof raw === 'object') {
    list = Object.entries(raw)
      .filter(([, v]) => v && typeof v === 'object')
      .map(([id, v]) => ({ id, ...v }));
  }
  for (const n of list) if (n && n.id != null) map.set(String(n.id), n);

  return {
    /** true when data/numbers.json exists */
    available: raw != null,
    size: map.size,
    /** {id, value, unit, text, source, data_version, verified, call_id} or null */
    get: (id) => map.get(String(id)) || null,
    has: (id) => map.has(String(id)),
    /**
     * The entry only if it has a value and is backed: verified against the call log, or resting on an
     * external source with a URL. Else null. Use this before putting a number into a text.
     */
    verified: (id) => {
      const n = map.get(String(id));
      return n && n.value != null && n.verified !== false && (receiptOf(n) || externalUrl(n)) ? n : null;
    },
    /** The receipt (call id) of a verified entry, else null. */
    receipt: (id) => receiptOf(map.get(String(id)))
  };
}

/**
 * The receipt of a registry entry: the top-level call_id that scripts/register.py sets once the
 * entry is verified against data/calllog.jsonl. Null while the entry is unverified.
 * Entries from the first draft without a `verified` field fall back to call_id or a 16-digit
 * hex id found in `source`.
 */
export function receiptOf(n) {
  if (!n) return null;
  if ('verified' in n) return n.verified && n.call_id ? String(n.call_id) : null;
  if (n.call_id) return String(n.call_id);
  const s = n.source;
  if (typeof s === 'string') {
    const m = s.match(/\b[0-9a-f]{16}\b/);
    return m ? m[0] : null;
  }
  if (s && typeof s === 'object' && s.call_id) return String(s.call_id);
  return null;
}

/** The URL of an entry that rests on an external source (source.kind 'external'), else null. */
export function externalUrl(n) {
  const s = n && n.source;
  return s && typeof s === 'object' && s.kind === 'external' && s.url ? String(s.url) : null;
}

/** True when the registry has the entry but it is not verified yet, or has no value yet. */
export function isUnverified(n) {
  return !!n && (n.verified === false || n.value == null);
}

/** One line on where a registry entry comes from when it is not a single toolkit call. */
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

const INT = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const ONE = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 });
const TWO = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });

/** 83230 -> "83,230", 1.768 -> "1.77". Strings pass through. */
export function formatValue(value) {
  if (value == null || value === '') return '';
  if (typeof value !== 'number' || !Number.isFinite(value)) return String(value);
  if (Number.isInteger(value) || Math.abs(value) >= 1000) return INT.format(value);
  if (Math.abs(value) >= 10) return ONE.format(value);
  return TWO.format(value);
}
