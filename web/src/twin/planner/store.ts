// Planner state shared by the scene (inside the R3F canvas) and the panels (outside it).
// A small external store read with useSyncExternalStore; no extra library.

import { useSyncExternalStore } from "react";
import type { Action, EvaluateRequest, Geom, ImpactObject, OptimizeRequest, Weights } from "./api";

export type Tool = "select" | string; // "select" or an object type key

export interface PlannerState {
  project: string;
  on: boolean;
  tool: Tool;
  /** Size per object type, in the type's unit. */
  sizes: Record<string, number>;
  actions: Action[];
  /** Earlier action lists, newest last, for undo. */
  past: Action[][];
  /** Key of the selected object: a plan object id, or the action id of a placed object. */
  selected: string | null;
  /** Geometry of the object being dragged, before it is committed. */
  live: { key: string; to: Geom } | null;
  /** Player weights per weighted group; missing keys use the model's defaults. */
  weights: Weights;
  /** Debounced evaluate request, shared so that scene and panel read one query. */
  evalBody: EvaluateRequest | null;
  optimize: OptimizeRequest | null;
  /** Object that the optimizer result re-places (plan object id or placed action id); null places a new one. */
  optimizeFor: string | null;
  showHeat: boolean;
  hoverCandidate: number | null;
}

const initial = (project: string): PlannerState => ({
  project,
  on: false,
  tool: "select",
  sizes: {},
  actions: [],
  past: [],
  selected: null,
  live: null,
  weights: {},
  evalBody: null,
  optimize: null,
  optimizeFor: null,
  showHeat: true,
  hoverCandidate: null,
});

let state: PlannerState = initial("");
const listeners = new Set<() => void>();

export function getPlanner(): PlannerState {
  return state;
}

export function setPlanner(patch: Partial<PlannerState> | ((s: PlannerState) => Partial<PlannerState>)) {
  const next = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...next };
  listeners.forEach((l) => l());
}

/** Starts a fresh planner when the twin opens another project. */
export function resetPlannerFor(project: string) {
  if (state.project !== project) setPlanner(initial(project));
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

export function usePlanner<T>(select: (s: PlannerState) => T): T {
  return useSyncExternalStore(subscribe, () => select(state));
}

// ---- Actions -------------------------------------------------------------

function nextId(actions: Action[]): string {
  const n = actions.reduce((m, a) => Math.max(m, Number(a.id.replace(/\D/g, "")) || 0), 0);
  return `a${n + 1}`;
}

const clearedOptimization = { optimize: null, optimizeFor: null, hoverCandidate: null };

function scenarioActions(current: PlannerState, actions: Action[]): Partial<PlannerState> {
  const removed = (key: string | null) => key !== null && (
    actions.some((a) => a.kind === "remove" && a.object_id === key)
    || (current.actions.some((a) => a.kind === "place" && a.id === key)
      && !actions.some((a) => a.kind === "place" && a.id === key))
  );

  return {
    actions,
    selected: removed(current.selected) ? null : current.selected,
    ...(removed(current.optimizeFor) ? clearedOptimization : {}),
  };
}

function commit(actions: Action[], extra: Partial<PlannerState> = {}) {
  setPlanner((s) => ({ ...scenarioActions(s, actions), past: [...s.past, s.actions].slice(-50), ...extra }));
}

/** An object as it stands in the scenario. */
export interface SceneObject {
  key: string;
  type: string;
  label: string;
  size: number;
  sizeUnit: string;
  status: "plan" | "moved" | "placed" | "removed";
  geometry: Geom;
  /** Where a moved object stood in the plan. */
  origin: Geom | null;
  planObject: ImpactObject | null;
  actionId: string | null;
}

export function sceneObjects(objects: ImpactObject[], actions: Action[], live: PlannerState["live"]): SceneObject[] {
  const last = new Map<string, Action>();
  for (const a of actions) if (a.object_id) last.set(a.object_id, a);
  const out: SceneObject[] = objects.map((o) => {
    const a = last.get(o.id);
    const moved = a?.kind === "move" && a.to;
    return {
      key: o.id,
      type: o.type,
      label: o.label,
      size: o.size,
      sizeUnit: o.size_unit,
      status: a?.kind === "remove" ? "removed" : moved ? "moved" : "plan",
      geometry: moved ? a.to! : o.geometry,
      origin: moved ? o.geometry : null,
      planObject: o,
      actionId: a?.id ?? null,
    };
  });
  for (const a of actions) {
    if (a.kind !== "place" || !a.to) continue;
    out.push({
      key: a.id,
      type: a.object_type,
      label: "",
      size: a.size ?? 0,
      sizeUnit: "",
      status: "placed",
      geometry: a.to,
      origin: null,
      planObject: null,
      actionId: a.id,
    });
  }
  if (live) {
    const o = out.find((x) => x.key === live.key);
    if (o) {
      if (o.status === "plan") {
        o.origin = o.geometry;
        o.status = "moved";
      }
      o.geometry = live.to;
    }
  }
  return out;
}

/**
 * The action list with one object at a new place: a placed object's action gets the
 * new target, a moved plan object's move action too, any other plan object a new move.
 */
export function withMove(actions: Action[], key: string, to: Geom, objects: ImpactObject[]): Action[] {
  const placed = actions.find((a) => a.id === key && a.kind === "place");
  if (placed) return actions.map((a) => (a === placed ? { ...a, to } : a));
  const obj = objects.find((o) => o.id === key);
  if (!obj) return actions;
  const existing = actions.find((a) => a.object_id === key && a.kind === "move");
  if (existing) return actions.map((a) => (a === existing ? { ...a, to } : a));
  const action: Action = {
    id: nextId(actions),
    kind: "move",
    object_type: obj.type,
    object_id: obj.id,
    from: obj.geometry,
    to,
    fill_origin: "swap",
    size: null,
  };
  return [...actions.filter((a) => a.object_id !== key), action];
}

/** Commits a move of an object (see withMove) and selects it. */
export function commitMove(key: string, to: Geom, objects: ImpactObject[]) {
  const next = withMove(state.actions, key, to, objects);
  if (next !== state.actions) commit(next, { selected: key, live: null });
  else setPlanner({ live: null });
}

export function placeObject(objectType: string, size: number, to: Geom) {
  const { actions } = state;
  const action: Action = { id: nextId(actions), kind: "place", object_type: objectType, object_id: null, from: null, to, fill_origin: null, size };
  commit([...actions, action], { selected: action.id });
}

/** Removes an object: a placed one loses its action, a plan object gets a remove action. */
export function removeObject(key: string, objects: ImpactObject[]) {
  const { actions } = state;
  if (actions.some((a) => a.id === key && a.kind === "place")) {
    commit(actions.filter((a) => a.id !== key), { selected: null });
    return;
  }
  const obj = objects.find((o) => o.id === key);
  if (!obj) return;
  const action: Action = { id: nextId(actions), kind: "remove", object_type: obj.type, object_id: obj.id, from: obj.geometry, to: null, fill_origin: null, size: null };
  commit([...actions.filter((a) => a.object_id !== key), action], { selected: null });
}

export function dropAction(id: string) {
  commit(state.actions.filter((a) => a.id !== id));
}

export function undo() {
  const actions = state.past.at(-1);
  if (!actions) return;
  setPlanner({ ...scenarioActions(state, actions), past: state.past.slice(0, -1), live: null });
}

export function resetToPlan() {
  if (state.actions.length) commit([], { ...clearedOptimization, selected: null, live: null });
}

/** Applies an optimizer candidate: re-places the object it was asked for, or places a new one. */
export function applyCandidate(geometry: Geom, objects: ImpactObject[]) {
  const { optimize, optimizeFor } = state;
  if (!optimize) return;
  if (optimizeFor) {
    commitMove(optimizeFor, geometry, objects);
    return;
  }
  placeObject(optimize.object_type, optimize.size, geometry);
  // A second candidate click moves the new object instead of adding another one.
  setPlanner({ optimizeFor: state.selected });
}
