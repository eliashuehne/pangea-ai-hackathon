import { Building2, Shapes, ShieldPlus, SolarPanel, Trees, Waves, type LucideIcon } from "lucide-react";
import { e1Set } from "../e1/code";
import type { Effect } from "./api";

/** The plan palette (E1, light set): what the plan plants or builds takes the plan hue. */
export const PLAN = e1Set("day");

/** Suitability ramp of the optimizer score, one hue: freed land (low) to plan hue (high). */
export const RAMP_STOPS: [string, string] = [PLAN.plan.freed, PLAN.hue.plan];
export const RAMP = `linear-gradient(90deg, ${RAMP_STOPS[0]}, ${RAMP_STOPS[1]})`;

/** Colour and icon per object type; unknown types get a neutral look. */
export const TYPE_STYLE: Record<string, { color: string; icon: LucideIcon }> = {
  park: { color: PLAN.hue.plan, icon: Trees },
  wetland: { color: PLAN.hue.plan, icon: Waves },
  housing: { color: PLAN.hue.plan, icon: Building2 },
  shelter: { color: PLAN.hue.plan, icon: ShieldPlus },
  solar_field: { color: PLAN.hue.plan, icon: SolarPanel },
};

export const typeStyle = (key: string) => TYPE_STYLE[key] ?? { color: PLAN.plan.ghost.color, icon: Shapes };

/** Colour of a changed cell by its use after the scenario. */
export const USE_COLOR: Record<string, string> = {
  park: PLAN.hue.plan,
  floodable_park: PLAN.hue.plan,
  wetland: PLAN.hue.plan,
  huerta: PLAN.hue.plan,
  residential: PLAN.hue.plan,
  solar: PLAN.hue.plan,
  facility: PLAN.hue.plan,
  bare: PLAN.plan.ghost.color,
  water: PLAN.hue.plan,
  other: PLAN.plan.ghost.color,
};

export const EFFECT_CLASS: Record<Effect, string> = {
  better: "bg-success/15 text-success",
  worse: "bg-destructive/15 text-destructive",
  same: "bg-muted text-muted-foreground",
  unavailable: "bg-muted/50 text-muted-foreground italic",
};

const UNIT_LABEL: Record<string, string> = { m2: "m²", share: "%", residents: "residents" };

export function unitLabel(unit: string): string {
  return UNIT_LABEL[unit] ?? unit;
}

function digits(unit: string, v: number): number {
  if (unit === "residents" || unit === "m2" || unit === "t" || unit === "m" || unit === "places") return 0;
  if (unit === "score") return 2;
  return Math.abs(v) >= 100 ? 1 : 2;
}

/** A number with its digits; millions as "4.28 M" so that the columns stay narrow. */
function num(v: number, unit: string): string {
  if (Math.abs(v) >= 1e6) return `${(v / 1e6).toLocaleString("en-US", { maximumFractionDigits: 2 })} M`;
  return v.toLocaleString("en-US", { maximumFractionDigits: digits(unit, v), minimumFractionDigits: 0 });
}

/** A value in its unit; shares as percent. */
export function formatValue(v: number | null | undefined, unit: string): string {
  if (v == null) return "n/a";
  if (unit === "share") return `${(v * 100).toLocaleString("en-US", { maximumFractionDigits: 1, minimumFractionDigits: 1 })} %`;
  const n = num(v, unit);
  return unit === "residents" ? n : `${n} ${unitLabel(unit)}`;
}

/** A change with its sign; shares in percentage points. */
export function formatDelta(v: number | null | undefined, unit: string): string {
  if (v == null) return "n/a";
  const sign = v > 0 ? "+" : v < 0 ? "−" : "±";
  const a = Math.abs(v);
  if (unit === "share") return `${sign}${(a * 100).toLocaleString("en-US", { maximumFractionDigits: 2 })} pp`;
  const n = num(a, unit);
  return unit === "residents" ? `${sign}${n}` : `${sign}${n} ${unitLabel(unit)}`;
}

export function formatScore(v: number | null | undefined): string {
  if (v == null) return "n/a";
  return `${v > 0 ? "+" : v < 0 ? "−" : "±"}${Math.abs(v).toFixed(2)}`;
}

export const scoreClass = (v: number | null | undefined) =>
  v == null || Math.abs(v) < 0.005 ? "text-muted-foreground" : v > 0 ? "text-success" : "text-destructive";
