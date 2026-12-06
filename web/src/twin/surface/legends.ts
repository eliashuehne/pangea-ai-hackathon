// The legends of the sheet "About the data": the assumptions and data limits of what is on screen.
//
// A layer brings its own legend: legends.set("<layer id>", () => html). The function returns the HTML
// for what the layer shows now, or "" while it shows nothing. A switch whose layer has set no legend
// gets one from what is known without the layer: its label, its note and the texts of its counters
// in the number register, which say how each number is defined.
//
// No number is typed here. A count comes from the API (the city parts) or from the register.

import type { CityMeta } from "../api";
import { shared } from "../core/expose";
import { formatValue, type Numbers } from "../core/numbers";
import { twin, type Control } from "../core/store";

type Legend = () => string | null | undefined;

/** The part of the sheet a legend goes in: the city on screen, a worst case or hazard, or the plan. */
export type Section = "scene" | "hazards" | "plan";

const byLayer = new Map<string, { fn: Legend; covers: string[]; section: Section }>();

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);

/**
 * The receipt of a fact: the call ids behind it. The sheet turns this mark into a button "Receipt" that
 * opens the logged calls (tool, data version, time, call id), so the ids do not stand in the text.
 */
export function receipt(calls: (string | null | undefined)[]): string {
  const ids = [...new Set(calls.filter((c): c is string => !!c))];
  return ids.length ? ` <span class="o2-src" data-calls="${esc(ids.join(","))}"></span>` : "";
}

/** One legend: a title, an optional colour of its subject, and one line per fact (HTML, each may end in a receipt()). */
export function legend(title: string, facts: string[], color?: string): string {
  const dot = color ? `<span class="o2-dot" style="--c:${esc(color)}"></span>` : "";
  return `<div class="o2-lg"><h4>${dot}${esc(title)}</h4>${facts.map((f) => `<div class="o2-fact">${f}</div>`).join("")}</div>`;
}

export const legends = {
  /**
   * The legend of a layer. `covers` names the switches the legend speaks for (default: the id itself),
   * so the surface writes no second legend for them.
   */
  set(id: string, fn: Legend, covers: string[] = [id], section: Section = "hazards"): () => void {
    const entry = { fn, covers, section };
    byLayer.set(id, entry);
    return () => {
      if (byLayer.get(id) === entry) byLayer.delete(id);
    };
  },
};

shared.legends = legends;

const counterIds = (c: Control): string[] => (typeof c.counter === "string" ? [c.counter] : [c.counter?.today, c.counter?.plan].filter((x): x is string => !!x));

/** A register number with its value first and its definition after, and its receipt. */
function definition(numbers: Numbers, id: string): string {
  const n = numbers.verified(id);
  if (!n || !n.text) return "";
  const unit = n.unit && n.unit !== "count" ? ` ${esc(n.unit)}` : "";
  const value = typeof n.value === "number" ? `<b class="o2-val">${esc(formatValue(n.value))}${unit}</b> · ` : "";
  return `${value}${esc(n.text)}${receipt([numbers.receipt(id)])}`;
}

function switchLegend(c: Control, numbers: Numbers): string {
  const texts = counterIds(c).map((id) => definition(numbers, id)).filter(Boolean);
  return legend(c.label, [...(c.note ? [esc(c.note)] : []), ...texts], c.color);
}

const PART_NAMES: Record<string, string> = { buildings: "buildings", roads: "road lines", trees: "trees" };

/** The city itself: how many buildings, road lines and trees the scene draws, and the calls they come from. */
function cityLegend(meta: CityMeta | null, cityName: string): string {
  if (!meta) return "";
  const parts = Object.entries(PART_NAMES)
    .filter(([key]) => meta.parts[key])
    .map(([key, name]) => `<span class="o2-stat"><b>${esc(formatValue(meta.parts[key].count))}</b>${name}</span>`);
  if (!parts.length) return "";
  const calls = Object.values(meta.parts).flatMap((p) => p.receipt_ids);
  return `<div class="o2-lg"><h4>${esc(cityName)}</h4><div class="o2-stats">${parts.join("")}</div><div class="o2-fact">Built from exports of the PangeAI toolkit.${receipt(calls)}</div></div>`;
}

export interface LegendInput {
  numbers: Numbers;
  meta: CityMeta | null;
  cityName: string;
  /** Register ids of the numbers the statement of the plan uses. */
  planIds: string[];
}

export interface LegendBlock {
  section: Section;
  html: string;
}

/** The legend blocks for the current state: the city, each layer, each switch that is on, the plan. */
export function legendBlocks({ numbers, meta, cityName, planIds }: LegendInput): LegendBlock[] {
  const s = twin.get();
  const out: LegendBlock[] = [];
  const city = cityLegend(meta, cityName);
  if (city) out.push({ section: "scene", html: city });
  const covered = new Set<string>();
  for (const { fn, covers, section } of byLayer.values()) {
    let html: string | null | undefined = null;
    try {
      html = fn();
    } catch {
      html = null;
    }
    if (!html) continue;
    out.push({ section, html });
    for (const id of covers) covered.add(id);
  }
  for (const c of twin.controls()) {
    if (s.on[c.id] && !covered.has(c.id)) out.push({ section: (c.group ?? "worst") === "worst" ? "hazards" : "scene", html: switchLegend(c, numbers) });
  }
  if (s.mode === "plan" && !covered.has("plan")) {
    const texts = planIds.map((id) => definition(numbers, id)).filter(Boolean);
    if (texts.length) out.push({ section: "plan", html: legend("The plan in numbers", texts) });
  }
  return out;
}
