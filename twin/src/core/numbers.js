// The number registry: data/numbers.json with entries {id, value, unit, call_id}.
// The twin shows no number that is typed into code. A number comes from the
// registry by id, or from a property of a data file (for example a plan district),
// and is shown together with its receipt. A missing id shows "receipt missing".

import { SOURCES } from './sources.js';

export async function createNumbers(io) {
  const raw = await io.optionalJson(SOURCES.numbers.path, null);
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
    /** {id, value, unit, call_id, ...} or null */
    get: (id) => map.get(String(id)) || null,
    has: (id) => map.has(String(id))
  };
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
