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
