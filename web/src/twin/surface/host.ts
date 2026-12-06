// The host of the surface for this scene: what the surface (index.js) reads and changes.
// Mode, switches, playback and the selection come from the store of the twin (../core/store.ts).
// Time of day, city model, ground, loading and the numbers come from the scene through the props
// of mount.tsx (../core/surface.ts). A flight publishes itself as shared.tour (../core/expose.ts).

import { api } from "@/app/api/client";
import type { CityMeta, CityOrtho } from "../api";
import { shared } from "../core/expose";
import { createNumbers, type Numbers, type RegisterNumber } from "../core/numbers";
import { twin, type Control } from "../core/store";
import type { SurfaceMountProps } from "../core/surface";
import { timeOptions } from "../viewPreferences";
import type { LoggedCall, SurfaceFlight, SurfaceHost, SurfaceOption } from "./index.js";
import { keys, switchKeys } from "./keys";
import { legendBlocks } from "./legends";

/** The flight as the deck.gl twin publishes it under shared.tour. */
interface Tour {
  scenes?: { title?: string; duration_s: number }[];
  total_s?: number;
  toggle(): void;
  go(index: number): void;
  state(): { phase: string; index: number; scene_t?: number; total_t?: number };
}

const tour = (): Tour | null => {
  const t = shared.tour as Tour | undefined;
  return t && typeof t.state === "function" ? t : null;
};

// Register ids of the statements, without the id of the project: the register finds both forms.
const FIGURES = {
  population: "city.population.residents",
  anyToday: "today.any_zone.residents_about",
  anyPlan: "plan.any_zone.residents",
  moves: "plan.moves.residents",
  moveMean: "plan.moves.mean_distance_m",
  heatGrain: "limits.hot_days.grain_km",
};

const TIMES: SurfaceOption[] = timeOptions.map((t) => ({ id: t.value, label: t.label, icon: t.value }));

export interface HostInput {
  /** The latest props of mount.tsx. */
  props(): SurfaceMountProps;
  /** The aerial photos of the project, null while they are unknown or the project has none. */
  ortho(): CityOrtho | null;
  /** The parts of the city with their counts and call ids, null while unknown. */
  meta(): CityMeta | null;
  /** Opens another page of the app without a reload. */
  open(href: string): void;
  /** The tools of the app that open from the menu, and the planner as the tool that takes the screen. */
  tools(): { id: string; label: string; on?: boolean }[];
  openTool(id: string): void;
  plannerOn(): boolean;
  closePlanner(): void;
}

export function twinHost(input: HostInput): SurfaceHost {
  // The register is rebuilt only when the scene hands over a new list.
  let list: RegisterNumber[] | undefined;
  let register: Numbers = createNumbers(undefined, input.props().project);
  const numbers = (): Numbers => {
    const p = input.props();
    if (p.numbers !== list) {
      list = p.numbers;
      register = createNumbers(list, p.project);
    }
    return register;
  };

  // The logged calls the API has for this project, loaded on the first click on a number.
  let calls: Promise<Map<string, LoggedCall>> | null = null;
  const loadCalls = () =>
    (calls ??= api.listReceipts(input.props().project).then(
      (r) => new Map(r.receipts.map((c) => [c.call_id, { tool: c.tool, data_version: c.data_version, ts_utc: c.ts_utc, args: c.args, response: { summary: c.summary } }])),
      // The fixture data source serves no logged calls: the register entry then says what it knows.
      () => new Map<string, LoggedCall>(),
    ));
  /** What a register entry itself says about its call: the tool and the data version. */
  const fromRegister = (callId: string): LoggedCall | null => {
    for (const n of list ?? []) {
      if (n.call_id !== callId) continue;
      const source = n.source as { kind?: string; tool?: string } | null | undefined;
      const version = (n as { data_version?: string | null }).data_version;
      if (source && typeof source === "object" && source.kind === "toolkit" && source.tool) return { tool: source.tool, data_version: version ?? null };
    }
    return null;
  };

  const ground = () => {
    const p = input.props();
    // What shows, not what was asked for: with overlays on, the scene can fall back from the 3D tiles to the generated city.
    return p.activeKind === "photoreal" ? "city3d" : p.photoGround ? "aerial" : "model";
  };

  return {
    get cityName() {
      return input.props().cityName;
    },
    figures: FIGURES,
    hint: "Drag to move, right-drag or Shift-drag to rotate and tilt, scroll to zoom. R switches what a drag does, Q and E turn the view.",
    tools: () => input.tools(),
    openTool: (id) => input.openTool(id),
    tool: () => (input.plannerOn() ? { label: "Planner" } : null),
    closeTool: () => input.closePlanner(),

    state() {
      const s = twin.get();
      const t = tour();
      let flight: SurfaceFlight | null = null;
      if (t && t.scenes && t.scenes.length) {
        const f = t.state();
        flight = { running: f.phase === "run", index: f.index, scene_t: f.scene_t ?? 0, total_t: f.total_t ?? 0, total_s: t.total_s ?? 0, scenes: t.scenes };
      }
      return { mode: s.mode, on: s.on, progress: s.progress, ground: ground(), time: input.props().view.time, flight };
    },
    // The register is there, or loading it failed (then the numbers show as missing, which is the case).
    ready: () => input.props().numbers !== undefined || !!input.props().error,
    controls() {
      const key = switchKeys();
      const s = twin.get();
      const register = numbers();
      // A switch that counts residents shows when the register of this city has residents in its zone today.
      // Without a count, or with a count of zero (landslide in Valencia: check_city counts nobody there and
      // the scene has no grid to draw), it stays out of the bar unless it is on.
      const hasData = (c: Control) => {
        const today = typeof c.counter === "string" ? c.counter : c.counter?.today;
        if (!today || register.size === 0 || s.on[c.id]) return true;
        const n = register.get(today);
        return !!n && n.value !== 0;
      };
      return twin
        .controls()
        .filter(hasData)
        .map((c) => ({ id: c.id, label: c.label, note: c.note, color: c.color, group: c.group, counter: c.counter, key: key.get(c.id) }));
    },
    grounds() {
      const p = input.props();
      const out: SurfaceOption[] = [{ id: "model", label: "Model", icon: "model", title: "City generated from the exports", key: "s" }];
      if (input.ortho()) out.push({ id: "aerial", label: "Aerial", icon: "aerial", title: "Aerial photo as the ground", key: "s" });
      if (p.photorealAvailable) out.push({ id: "city3d", label: "3D city", icon: "city3d", title: "Photorealistic 3D tiles", key: "s" });
      return out;
    },
    times: () => TIMES,

    setMode: (mode) => twin.set({ mode }),
    toggle: (id) => twin.toggle(id),
    setAll: (on) => twin.allWorstCases(on),
    setGround(id) {
      const p = input.props();
      if (id === "city3d") return p.changeView({ ...p.view, model: "photoreal" });
      if (p.view.model !== "generated") p.changeView({ ...p.view, model: "generated" });
      p.setGroundMode(id === "aerial" ? "photo" : "map");
    },
    setTime(id) {
      const p = input.props();
      const time = timeOptions.find((t) => t.value === id);
      if (time) p.changeView({ ...p.view, time: time.value });
    },
    toggleFlight: () => tour()?.toggle(),
    goToScene: (index) => tour()?.go(index),
    select: () => twin.select(null),
    onChange: (fn) => twin.subscribe(fn),

    numbers: { get: (id) => numbers().get(id) },
    async receipt(callId) {
      const known = (await loadCalls()).get(callId);
      return known ?? fromRegister(callId);
    },
    legends: () => legendBlocks({ numbers: numbers(), meta: input.meta(), cityName: input.props().cityName, planIds: [FIGURES.anyPlan, FIGURES.moves, FIGURES.moveMean] }),
    keys: () => keys.list(),
    notices() {
      const p = input.props();
      const out: { text: string; tone?: string }[] = [];
      if (p.error) out.push({ text: `Could not load the city: ${p.error}`, tone: "bad" });
      else if (p.loading.length) out.push({ text: `Building ${p.loading.join(", ")}`, tone: "loading" });
      if (p.groundMode === "photo" && !p.photoGround && p.activeKind === "generated" && input.ortho()) out.push({ text: "Loading the aerial photo", tone: "loading" });
      return out;
    },
    credits() {
      const o = input.ortho();
      return o && ground() === "aerial" ? [`Aerial photo: ${o.attribution}`] : [];
    },
    links: () => [{ label: "All projects", href: "/" }],
    open: (href) => input.open(href),
  };
}
