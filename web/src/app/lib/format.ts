const integer = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const oneDecimal = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });

export function formatInt(value: number | null | undefined): string {
  return value == null ? "n/a" : integer.format(value);
}

export function formatKm2(value: number | null | undefined): string {
  return value == null ? "n/a" : `${oneDecimal.format(value)} km²`;
}

export function formatShare(value: number | null | undefined): string {
  return value == null ? "n/a" : `${oneDecimal.format(value * 100)} %`;
}

const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

export function formatResidents(value: number | null | undefined): string {
  return value == null ? "n/a" : `${compact.format(value).toLowerCase()} residents`;
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export const ADMIN_LEVELS: { value: number; label: string }[] = [
  { value: 2, label: "2: country" },
  { value: 4, label: "4: region or state" },
  { value: 6, label: "6: county or district" },
  { value: 7, label: "7: municipality in some countries" },
  { value: 8, label: "8: city or town" },
  { value: 9, label: "9: city district" },
  { value: 10, label: "10: neighbourhood" },
];

const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 365 * 86400],
  ["month", 30 * 86400],
  ["week", 7 * 86400],
  ["day", 86400],
  ["hour", 3600],
  ["minute", 60],
];

// "5 minutes ago", "yesterday"; "just now" under a minute.
export function formatAgo(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "";
  const time = new Date(iso).getTime();
  if (Number.isNaN(time)) return "";
  const seconds = (time - now) / 1000;
  for (const [unit, size] of STEPS) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return "just now";
}

const UNITS = ["B", "kB", "MB", "GB", "TB"];

// Bytes in decimal units (1 MB = 1,000,000 bytes), as disks and Postgres report them.
export function formatBytes(value: number | null | undefined): string {
  if (value == null) return "n/a";
  let size = value;
  let unit = 0;
  while (size >= 1000 && unit < UNITS.length - 1) {
    size /= 1000;
    unit += 1;
  }
  return `${unit === 0 ? integer.format(size) : oneDecimal.format(size)} ${UNITS[unit]}`;
}
