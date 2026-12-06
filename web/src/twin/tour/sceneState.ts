// What a scene of the flight switches: mode and switches, folded over all scenes before it.
//
// A scene lists only what it changes (`set`, and `steps[].set` inside the scene). The state of scene i
// is therefore the sum of every scene up to it. Folding it here means a jump to a scene, a single-scene
// take and the full flight all reach the same state. Carried over from twin/src/tour.js (branch twin).
// This file has no state; the flight passes the result to `twin.set`.

import type { Control, Mode, TwinPatch } from "../core/store";

/** `all` sets every worst case; `on` sets single switches and wins over `all`. */
export interface SceneSet {
  mode?: Mode;
  all?: boolean;
  on?: Record<string, boolean>;
}

export interface SceneSwitching {
  set?: SceneSet | null;
  steps?: { set?: SceneSet | null }[];
}

const worstIds = (controls: readonly Control[]) => controls.filter((c) => (c.group ?? "worst") === "worst").map((c) => c.id);

function apply(state: Required<Pick<TwinPatch, "mode" | "on">>, patch: SceneSet | null | undefined, worst: string[]) {
  if (!patch) return;
  if (patch.mode) state.mode = patch.mode;
  if (patch.all != null) for (const id of worst) state.on[id] = !!patch.all;
  if (patch.on) for (const [id, v] of Object.entries(patch.on)) state.on[id] = !!v;
}

/** Every switch id a scene list names. They all start off, so a jump back switches off what a later scene switched on. */
export function namedSwitches(scenes: readonly SceneSwitching[]): string[] {
  const ids = new Set<string>();
  for (const s of scenes) for (const p of [s.set, ...(s.steps ?? []).map((x) => x.set)]) for (const id of Object.keys(p?.on ?? {})) ids.add(id);
  return [...ids];
}

/**
 * The state at the start of scene `index`, or at its end with `withSteps`.
 * Only switches that a layer has registered are returned, so a scene can name a layer that is not ported yet.
 */
export function stateFor(scenes: readonly SceneSwitching[], index: number, withSteps: boolean, controls: readonly Control[]): Required<Pick<TwinPatch, "mode" | "on">> {
  const worst = worstIds(controls);
  const state: Required<Pick<TwinPatch, "mode" | "on">> = { mode: "today", on: {} };
  for (const id of [...worst, ...namedSwitches(scenes)]) state.on[id] = false;
  for (let k = 0; k <= index && k < scenes.length; k++) {
    apply(state, scenes[k].set, worst);
    if (k < index || withSteps) for (const step of scenes[k].steps ?? []) apply(state, step.set, worst);
  }
  const known = new Set(controls.map((c) => c.id));
  state.on = Object.fromEntries(Object.entries(state.on).filter(([id]) => known.has(id)));
  return state;
}

/** The patch of one step inside a scene, for `twin.set` while the scene plays. */
export function stepPatch(patch: SceneSet | null | undefined, controls: readonly Control[]): TwinPatch {
  const state: Required<Pick<TwinPatch, "mode" | "on">> = { mode: "today", on: {} };
  apply(state, patch, worstIds(controls));
  const known = new Set(controls.map((c) => c.id));
  const on = Object.fromEntries(Object.entries(state.on).filter(([id]) => known.has(id)));
  return patch?.mode ? { mode: patch.mode, on } : { on };
}
