// The state of the twin and how it moves in time. One store per page.
//
// The contract is the one of the deck.gl twin (twin/src/core/main.js on the branch twin), so that its
// scene list, its switch ids and its recorders carry over: mode, plan, on, progress, t, selection.
// A layer reads the store; it never keeps a clock of its own. README.md in this folder has the rules.

import { useSyncExternalStore } from "react";

export type Mode = "today" | "plan";

/** A switch of the twin: a worst case or a layer. A layer registers its switches when it loads. */
export interface Control {
  id: string;
  label: string;
  note?: string;
  color?: string;
  key?: string;
  /** "worst" (default): a worst case, shown in the bar and switched by allWorstCases. Anything else: a layer. */
  group?: string;
  /** Seconds the switch plays from 0 to 1 (default 6) and back to 0 (default 1.5). */
  duration_s?: number;
  fade_s?: number;
  /** Ids of the number register that the surface shows with the switch. */
  counter?: string | { today?: string; plan?: string };
  /** The key of the grid the switch draws (GET /city/grids). The surface shows the switch only for a project that has this grid. */
  grid?: string;
}

/** One row of a card. `receipt` is a call id; `number` is an id of the register (value, unit and receipt come from there). */
export interface CardRow {
  label: string;
  value?: string | number | null;
  unit?: string;
  receipt?: string | null;
  status?: string;
  number?: string;
}

/** What a click on an object shows: the same format as in the deck.gl twin. */
export interface Card {
  kicker?: string;
  title?: string;
  rows?: CardRow[];
  note?: string;
  source?: string;
  lead?: unknown;
  compare?: unknown;
}

export interface TwinState {
  mode: Mode;
  /** 0 = today, 1 = plan. Follows `mode` over PLAN_UP_S and PLAN_DOWN_S. */
  plan: number;
  on: Record<string, boolean>;
  /** 0 to 1 per switch: how far its playback has come. Changes every frame; read it in useFrame. */
  progress: Record<string, number>;
  /** Seconds since load, on the clock of the frame loop. */
  t: number;
  selection: Card | null;
  /** Selected proposal ref/commit for plan.* layers, null to use the project default. */
  proposal: string | null;
}

export interface TwinPatch {
  mode?: Mode;
  on?: Record<string, boolean>;
  /** Sets a playback value by hand. It stays until the switch is set again. */
  progress?: Record<string, number>;
  /** Sets the plan share by hand. It stays until the mode is set again. */
  plan?: number;
}

/**
 * ?pace=N plays every playback (worst cases, layers, plan) N times as fast, for recordings that need a
 * short take (the film's closing sequence of five cities, 6 December). Default 1.
 */
const PACE = (() => {
  if (typeof window === "undefined") return 1;
  const v = Number(new URLSearchParams(window.location.search).get("pace"));
  return Number.isFinite(v) && v > 0 ? v : 1;
})();

export const PLAN_UP_S = 5;
export const PLAN_DOWN_S = 3;
export const DURATION_S = 6;
export const FADE_S = 1.5;

const clamp01 = (v: number) => Math.max(0, Math.min(1, Number(v) || 0));

export function createTwinStore() {
  let state: TwinState = { mode: "today", plan: 0, on: {}, progress: {}, t: 0, selection: null, proposal: null };
  const controls: Control[] = [];
  const manual: Record<string, boolean> = {};
  let manualPlan = false;
  const listeners = new Set<() => void>();
  // A new state object on every discrete change, so that React re-renders. plan, progress and t change in
  // place every frame and do not notify: a component that needs them reads them in useFrame.
  const emit = () => {
    state = { ...state };
    for (const fn of listeners) fn();
  };
  const settle = () => {
    if (!manualPlan) state.plan = state.mode === "plan" ? 1 : 0;
    for (const c of controls) if (!manual[c.id]) state.progress[c.id] = state.on[c.id] ? 1 : 0;
  };

  const store = {
    get: () => state,
    subscribe(fn: () => void) {
      listeners.add(fn);
      return () => {
        listeners.delete(fn);
      };
    },
    controls: () => controls,
    /** A layer adds its switches. An id that exists already is kept as it is. */
    register(list: Control[]) {
      let added = false;
      for (const c of list) {
        if (controls.some((x) => x.id === c.id)) continue;
        controls.push(c);
        state.on = { ...state.on, [c.id]: !!state.on[c.id] };
        state.progress[c.id] = state.progress[c.id] ?? (state.on[c.id] ? 1 : 0);
        added = true;
      }
      if (added) emit();
    },
    /** Changes the state. With `instant` every playback jumps to its end (for a start state and for cuts). */
    set(patch: TwinPatch = {}, { instant = false }: { instant?: boolean } = {}) {
      if (patch.mode && patch.mode !== state.mode) {
        state.mode = patch.mode;
        manualPlan = false;
      }
      if (patch.on) {
        const on = { ...state.on };
        for (const [id, v] of Object.entries(patch.on)) {
          on[id] = !!v;
          manual[id] = false;
        }
        state.on = on;
      }
      if (patch.progress) {
        for (const [id, v] of Object.entries(patch.progress)) {
          state.progress[id] = clamp01(v);
          manual[id] = true;
        }
      }
      if (typeof patch.plan === "number") {
        state.plan = clamp01(patch.plan);
        manualPlan = true;
      }
      if (instant) settle();
      emit();
    },
    toggle(id: string) {
      store.set({ on: { [id]: !state.on[id] } });
    },
    /** Switches every worst case. Without an argument: all on, or all off when all are on. */
    allWorstCases(on?: boolean) {
      const ids = controls.filter((c) => (c.group ?? "worst") === "worst").map((c) => c.id);
      const target = on ?? !ids.every((id) => state.on[id]);
      store.set({ on: Object.fromEntries(ids.map((id) => [id, target])) });
    },
    select(card: Card | null) {
      state.selection = card;
      emit();
    },
    setProposal(proposal: string | null) {
      if (state.proposal === proposal) return;
      state.proposal = proposal;
      emit();
    },
    /**
     * One step of the clock, called once per frame with the frame's dt in seconds. Returns true while a
     * playback is under way. dt comes from the frame loop, so a recorder that slows or sets the page clock
     * moves the twin with it.
     */
    step(dt: number, pace = 1) {
      const d0 = Math.min(0.25, Math.max(0, dt));
      state.t += d0;
      const d = d0 * PACE * pace;
      let moving = false;
      if (!manualPlan) {
        const target = state.mode === "plan" ? 1 : 0;
        if (state.plan !== target) {
          const rate = d / (target > state.plan ? PLAN_UP_S : PLAN_DOWN_S);
          state.plan = target > state.plan ? Math.min(1, state.plan + rate) : Math.max(0, state.plan - rate);
          moving = true;
        }
      }
      for (const c of controls) {
        if (manual[c.id]) continue;
        const target = state.on[c.id] ? 1 : 0;
        const cur = state.progress[c.id] ?? 0;
        if (cur === target) continue;
        const rate = d / (target > cur ? (c.duration_s ?? DURATION_S) : (c.fade_s ?? FADE_S));
        state.progress[c.id] = target > cur ? Math.min(1, cur + rate) : Math.max(0, cur - rate);
        moving = true;
      }
      return moving;
    },
  };
  return store;
}

export type TwinStore = ReturnType<typeof createTwinStore>;

/** The store of this page. */
export const twin = createTwinStore();

/** Reads a part of the state in a component. Re-renders on discrete changes (mode, switches, selection). */
export function useTwin<T>(select: (state: TwinState) => T): T {
  return select(useSyncExternalStore(twin.subscribe, twin.get));
}

/** t² (3 - 2t): the ease the deck.gl twin uses for playback values. */
export const smooth = (t: number) => {
  const x = clamp01(t);
  return x * x * (3 - 2 * x);
};
