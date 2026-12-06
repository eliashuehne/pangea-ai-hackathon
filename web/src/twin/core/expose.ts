// The twin on window.twin, for the console, for tests and for recorders, with the same names as in the
// deck.gl twin: twin.state, twin.set(), twin.toggle(), twin.view.get() and twin.shared for parts that
// publish something (a flight publishes twin.shared.tour).

import { twin } from "./store";
import { view } from "./view";

export interface TwinWindow {
  readonly state: ReturnType<typeof twin.get>;
  set: typeof twin.set;
  toggle: typeof twin.toggle;
  allWorstCases: typeof twin.allWorstCases;
  select: typeof twin.select;
  controls: typeof twin.controls;
  view: typeof view;
  shared: Record<string, unknown>;
}

declare global {
  interface Window {
    twin?: TwinWindow;
  }
}

export const shared: Record<string, unknown> = {};

export function exposeTwin() {
  if (typeof window === "undefined" || window.twin) return;
  window.twin = {
    get state() {
      return twin.get();
    },
    set: twin.set,
    toggle: twin.toggle,
    allWorstCases: twin.allWorstCases,
    select: twin.select,
    controls: twin.controls,
    view,
    shared,
  };
}

const ALIAS: Record<string, string> = { flood_river: "river", flood_coast: "coast", wildfire: "fire" };

/**
 * Start state from the URL, with the parameter names of the deck.gl twin:
 * ?mode=plan  ?on=river,coast,fire  ?view=lon,lat,zoom,pitch,bearing
 * (?scenario=proposal and the long hazard names of this scene are accepted as well.)
 * Playback jumps to its end, so a link or a recorder opens a finished picture.
 */
export function startFromUrl(search: string) {
  const q = new URLSearchParams(search);
  const on: Record<string, boolean> = {};
  for (const id of (q.get("on") ?? "").split(",").map((s) => s.trim()).filter(Boolean)) on[ALIAS[id] ?? id] = true;
  const plan = q.get("mode") === "plan" || q.get("scenario") === "proposal";
  if (plan || Object.keys(on).length) twin.set({ mode: plan ? "plan" : "today", on }, { instant: true });
  const v = (q.get("view") ?? "").split(",").map(Number);
  if (v.length === 5 && v.every(Number.isFinite)) view.set({ longitude: v[0], latitude: v[1], zoom: v[2], pitch: v[3], bearing: v[4] });
}
