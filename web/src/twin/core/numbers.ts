// When a number counts as backed, and how it is written. The rule is the one of the deck.gl twin
// (twin/src/core/numbers.js): no number is typed into code; it comes from the register by its id and is
// shown with its receipt. A number without a receipt is not put into a text.

export interface RegisterNumber {
  id: string;
  value: number | string | null;
  unit: string;
  text: string;
  verified?: boolean;
  call_id?: string | null;
  source?: unknown;
}

/**
 * The receipt of a register entry: the top-level call_id that the register sets once the entry is
 * verified against the call log. Null while the entry is unverified. Entries without a `verified`
 * field fall back to call_id or a 16-digit hex id found in `source`.
 */
export function receiptOf(n: RegisterNumber | null | undefined): string | null {
  if (!n) return null;
  if ("verified" in n && n.verified !== undefined) return n.verified && n.call_id ? String(n.call_id) : null;
  if (n.call_id) return String(n.call_id);
  const s = n.source;
  if (typeof s === "string") {
    const m = s.match(/\b[0-9a-f]{16}\b/);
    return m ? m[0] : null;
  }
  if (s && typeof s === "object" && "call_id" in s && s.call_id) return String(s.call_id);
  return null;
}

/** The URL of an entry that rests on an external source (source.kind "external"), else null. */
export function externalUrl(n: RegisterNumber | null | undefined): string | null {
  const s = n?.source as { kind?: string; url?: string } | undefined;
  return s && typeof s === "object" && s.kind === "external" && s.url ? String(s.url) : null;
}

/** True when the entry has a value and is backed: verified against the call log, or resting on an external source with a URL. */
export function isBacked(n: RegisterNumber | null | undefined): n is RegisterNumber {
  return !!n && n.value != null && n.verified !== false && !!(receiptOf(n) || externalUrl(n));
}

/**
 * The register of one project. Ids are "<project>.<rest>"; both the full id and the rest find an entry.
 * `verified(id)` is the entry only if it is backed: use it before a number goes into a caption or a card.
 * A counter of a switch is stricter: it needs `receipt(id)`, an external URL is not enough.
 */
export function createNumbers(list: RegisterNumber[] | undefined, project: string) {
  const map = new Map<string, RegisterNumber>();
  for (const n of list ?? []) {
    if (!n || n.id == null) continue;
    const id = String(n.id);
    map.set(id, n);
    if (id.startsWith(`${project}.`)) map.set(id.slice(project.length + 1), n);
  }
  const get = (id: string) => map.get(String(id)) ?? null;
  return {
    size: map.size,
    get,
    has: (id: string) => map.has(String(id)),
    verified: (id: string) => {
      const n = get(id);
      return isBacked(n) ? n : null;
    },
    receipt: (id: string) => receiptOf(get(id)),
  };
}

export type Numbers = ReturnType<typeof createNumbers>;

const INT = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const ONE = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const TWO = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

/** 83230 -> "83,230", 1.768 -> "1.77". Strings pass through. */
export function formatValue(value: unknown): string {
  if (value == null || value === "") return "";
  if (typeof value !== "number" || !Number.isFinite(value)) return String(value);
  if (Number.isInteger(value) || Math.abs(value) >= 1000) return INT.format(value);
  if (Math.abs(value) >= 10) return ONE.format(value);
  return TWO.format(value);
}
