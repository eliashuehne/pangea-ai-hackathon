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

const byLayer = new Map<string, { fn: Legend; covers: string[] }>();

export const legends = {
  /**
   * The legend of a layer. `covers` names the switches the legend speaks for (default: the id itself),
   * so the surface writes no second legend for them.
   */
  set(id: string, fn: Legend, covers: string[] = [id]): () => void {
    const entry = { fn, covers };
    byLayer.set(id, entry);
    return () => {
      if (byLayer.get(id) === entry) byLayer.delete(id);
    };
  },
};

shared.legends = legends;

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);

const counterIds = (c: Control): string[] => (typeof c.counter === "string" ? [c.counter] : [c.counter?.today, c.counter?.plan].filter((x): x is string => !!x));

/** The definition of a register number as its text says it, with the call id of its receipt. */
function definition(numbers: Numbers, id: string): string {
  const n = numbers.verified(id);
  if (!n || !n.text) return "";
  const call = numbers.receipt(id);
  return `<p>${esc(n.text)}${call ? ` <small>call_id ${esc(call)}</small>` : ""}</p>`;
}

function switchLegend(c: Control, numbers: Numbers): string {
  const texts = counterIds(c).map((id) => definition(numbers, id)).filter(Boolean);
  return `<p><b>${esc(c.label)}</b>${c.note ? ` · ${esc(c.note)}` : ""}</p>${texts.join("")}`;
}

const PART_NAMES: Record<string, string> = { buildings: "buildings", roads: "road lines", trees: "trees" };

/** The city itself: how many buildings, road lines and trees the scene draws, and the calls they come from. */
function cityLegend(meta: CityMeta | null, cityName: string): string {
  if (!meta) return "";
  const parts = Object.entries(PART_NAMES)
    .map(([key, name]) => (meta.parts[key] ? `${esc(formatValue(meta.parts[key].count))} ${name}` : ""))
    .filter(Boolean);
  if (!parts.length) return "";
  const calls = [...new Set(Object.values(meta.parts).flatMap((p) => p.receipt_ids))];
  return `<p><b>${esc(cityName)}</b> · the city of this scene</p><p>The scene draws ${parts.join(", ")} from exports of the PangeAI toolkit.${calls.length ? ` <small>call_id ${calls.map(esc).join(", ")}</small>` : ""}</p>`;
}

export interface LegendInput {
  numbers: Numbers;
  meta: CityMeta | null;
  cityName: string;
  /** Register ids of the numbers the statement of the plan uses. */
  planIds: string[];
}

/** The legend blocks for the current state, as HTML: the city, each layer, each switch that is on, the plan. */
export function legendBlocks({ numbers, meta, cityName, planIds }: LegendInput): string[] {
  const s = twin.get();
  const out: string[] = [];
  const city = cityLegend(meta, cityName);
  if (city) out.push(city);
  const covered = new Set<string>();
  for (const { fn, covers } of byLayer.values()) {
    let html: string | null | undefined = null;
    try {
      html = fn();
    } catch {
      html = null;
    }
    if (!html) continue;
    out.push(html);
    for (const id of covers) covered.add(id);
  }
  for (const c of twin.controls()) if (s.on[c.id] && !covered.has(c.id)) out.push(switchLegend(c, numbers));
  if (s.mode === "plan" && !covered.has("plan")) {
    const texts = planIds.map((id) => definition(numbers, id)).filter(Boolean);
    if (texts.length) out.push(`<p><b>Plan</b></p>${texts.join("")}`);
  }
  return out;
}
