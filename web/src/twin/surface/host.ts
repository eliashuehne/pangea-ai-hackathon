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
import { keys, showSwitches, switchKeys } from "./keys";
import { legendBlocks } from "./legends";
import { closeProposalFlight, currentProposalFlight, subscribeProposalFlight } from "../tour/proposal";
import { changeMode, compareChanges, currentChanges, resumeChanges, subscribeToChanges } from "../tour/saveCity";

/** The flight as the deck.gl twin publishes it under shared.tour. */
interface Tour {
  scenes?: { title?: string; duration_s: number }[];
  total_s?: number;
  /** Scene seconds per real second (tour/engine.ts); the clock of the bar shows real seconds. */
  rate?: number;
  toggle(): void;
  go(index: number): void;
  state(): { phase: string; holding?: boolean; index: number; scene_t?: number; total_t?: number };
}

const tour = (): Tour | null => {
  const t = shared.tour as Tour | undefined;
  return t && typeof t.state === "function" ? t : null;
};

// Register ids of the statements, without the id of the project: the register finds both forms.
const FIGURES = {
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
  saveCity: NonNullable<SurfaceHost["saveCity"]>;
  tools(): { id: string; label: string; on?: boolean }[];
  openTool(id: string): void;
  plannerOn(): boolean;
  closePlanner(): void;
  startCityFlight(): boolean;
  staticFlight(): boolean;
  proposalFlight(): { available: boolean; start(): void; cancel(): boolean; chooseStory(story: "default" | "smart"): void };
  planAlgo(): "default" | "smart";
  planBusy(): boolean;
  setPlanAlgo(algo: "default" | "smart"): void;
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
  let receiptCommit: string | undefined;
  const loadCalls = () => {
    const commit = currentChanges(input.props().project)?.commit;
    if (receiptCommit !== commit) {
      receiptCommit = commit;
      calls = null;
    }
    return (calls ??= api.listReceipts(input.props().project).then(
      (r) => new Map(r.receipts.map((c) => [c.call_id, { tool: c.tool, data_version: c.data_version, ts_utc: c.ts_utc, args: c.args, response: { summary: c.summary } }])),
      // The fixture data source serves no logged calls: the register entry then says what it knows.
      () => new Map<string, LoggedCall>(),
    ));
  };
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

  // A switch that names a grid shows only for a project that has this grid (Valencia has no landslide grid,
  // Karachi no aerial photo and no landslide grid). A switch that is on stays, so it can be switched off.
  const visible = (): Control[] => {
    const grids = input.props().grids;
    const on = twin.get().on;
    return twin.controls().filter((c) => !c.grid || !grids || grids.includes(c.grid) || !!on[c.id]);
  };
  showSwitches(visible);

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
    saveCity: () => input.saveCity(),
    openTool: (id) => input.openTool(id),
    tool: () => (input.plannerOn() ? { label: "Planner" } : null),
    closeTool: () => input.closePlanner(),

    state() {
      const s = twin.get();
      const changes = currentChanges(input.props().project);
      const proposal = currentProposalFlight(input.props().project);
      const t = proposal?.tour.api ?? changes?.tour.api ?? tour();
      let flight: SurfaceFlight | null = null;
      if (t && t.scenes && t.scenes.length) {
        const f = t.state();
        const rate = t.rate || 1;
        flight = {
          proposal: !!proposal, holding: f.holding, running: !!proposal || (f.phase === "run" && !(changes && f.holding)),
          paused: f.phase === "paused", generated: !!changes, index: f.index, scene_t: f.scene_t ?? 0,
          total_t: (f.total_t ?? 0) / rate, total_s: (t.total_s ?? 0) / rate, scenes: t.scenes,
        };
      }
      if (!flight && input.proposalFlight().available) {
        flight = { running: false, index: -1, scene_t: 0, total_t: 0, total_s: 180, scenes: [] };
      }
      return {
        mode: changes ? changeMode(changes) : s.mode,
        planAlgo: input.planAlgo(),
        planBusy: input.planBusy(),
        on: s.on,
        progress: s.progress,
        ground: ground(),
        time: input.props().view.time,
        flight,
      };
    },
    // The register and the grids are there, or loading failed (then the numbers show as missing, which is the case).
    ready() {
      const p = input.props();
      return (p.numbers !== undefined && p.grids !== undefined) || !!p.error;
    },
    controls() {
      const key = switchKeys();
      return visible().map((c) => ({ id: c.id, label: c.label, note: c.note, color: c.color, group: c.group, counter: c.counter, key: key.get(c.id) }));
    },
    grounds() {
      const p = input.props();
      const out: SurfaceOption[] = [{ id: "model", label: "Model", icon: "model", title: "City generated from the exports", key: "s" }];
      if (input.ortho()) out.push({ id: "aerial", label: "Aerial", icon: "aerial", title: "Aerial photo as the ground", key: "s" });
      if (p.photorealAvailable) out.push({ id: "city3d", label: "3D city", icon: "city3d", title: "Photorealistic 3D tiles", key: "s" });
      return out;
    },
    times: () => TIMES,

    setMode(mode) {
      const project = input.props().project;
      if (currentChanges(project)) compareChanges(project, mode);
      else twin.set({ mode });
    },
    setPlanAlgo: (algo) => input.setPlanAlgo(algo),
    toggle: (id) => twin.toggle(id),
    // All worst cases that show for this project: one the project has no grid for stays off.
    setAll(on) {
      const ids = visible().filter((c) => (c.group ?? "worst") === "worst").map((c) => c.id);
      const state = twin.get().on;
      const target = on ?? !ids.every((id) => state[id]);
      twin.set({ on: Object.fromEntries(ids.map((id) => [id, target])) });
    },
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
    startCityFlight: () => input.startCityFlight(),
    flightChoices: () => input.proposalFlight().available
      ? (input.staticFlight() ? ["default", "smart", "static"] : ["default", "smart"])
      : (input.staticFlight() ? ["static"] : []),
    chooseFlight(choice) {
      if (choice === "static") input.startCityFlight();
      else input.proposalFlight().chooseStory(choice);
    },
    toggleFlight() {
      const project = input.props().project;
      const active = currentProposalFlight(project);
      if (active) active.tour.toggle();
      else if (currentChanges(project)) resumeChanges(project);
      else if (tour() && input.props().project === "valencia") {
        const state = tour()?.state();
        if (state && state.index >= 0 && !state.holding) tour()?.toggle();
        else input.startCityFlight();
      }
      else if (tour()?.state().phase === "run" && !tour()?.state().holding) tour()?.toggle();
      else if (input.proposalFlight().available) input.proposalFlight().start();
      else tour()?.toggle();
    },
    goToScene(index) {
      const project = input.props().project;
      const active = currentProposalFlight(project);
      if (active) active.tour.go(index);
      else if (currentChanges(project)) resumeChanges(project, index);
      else tour()?.go(index);
    },
    closeFlight: () => { closeProposalFlight(input.props().project); },
    flightEvidence() {
      const active = currentProposalFlight(input.props().project);
      const outcome = active?.flight.outcome;
      if (!outcome || !active) return;
      active.tour.pause();
      twin.select({
        title: "Modeled exposure", kicker: "Flight evidence",
        rows: [
          { label: "Today", value: outcome.today, unit: "residents" },
          { label: active.label, value: outcome.plan, unit: "residents" },
          ...outcome.receipt_ids.map((id) => ({ label: "Input receipt", value: id, receipt: id })),
        ],
        note: outcome.limitation ?? undefined,
      });
    },
    select: () => twin.select(null),
    onChange(fn) {
      const offTwin = twin.subscribe(fn);
      const offChanges = subscribeToChanges(fn);
      const offProposal = subscribeProposalFlight(fn);
      return () => { offTwin(); offChanges(); offProposal(); };
    },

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
      if (!o) return [];
      // The model ground draws the region around the city from the same aerial photos
      // (scene/surroundings.ts), so their licence line shows there too.
      const g = ground();
      return g === "aerial" ? [`Aerial photo: ${o.attribution}`] : g === "model" ? [`Surroundings: ${o.attribution}`] : [];
    },
    links: () => [{ label: "All projects", href: "/" }],
    open: (href) => input.open(href),
  };
}
