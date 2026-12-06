import { useSyncExternalStore } from "react";
import type { SaveCityRun, SaveCityScene } from "@/app/api/saveCity";
import { shared } from "../core/expose";
import { twin, type Card, type Mode } from "../core/store";
import { view as mapView, type MapView } from "../core/view";
import { createTour, type CameraPlan, type TourEngine, type TourScene, type TourState, type Transition } from "./engine";

/** Per scene id: its length and the way into it, for flights whose scenes come with timing (the utopia). */
export type FlightHints = Record<string, { duration_s?: number | null; in?: Transition | null; in_s?: number | null; reveal_s?: number | null }>;

interface CityChanges {
  project: string;
  runId: string;
  commit: string;
  scenes: SaveCityScene[];
  tour: TourEngine;
  comparison: Mode | null;
  reasons: Record<string, string>;
}

let playback: CityChanges | null = null;
const listeners = new Set<() => void>();

function publish(next: CityChanges | null) {
  playback = next;
  for (const notify of listeners) notify();
}

export function currentChanges(project: string) {
  return playback?.project === project ? playback : null;
}

export function useCityChanges(project: string) {
  return useSyncExternalStore(subscribeToChanges, () => currentChanges(project));
}

export function subscribeToChanges(notify: () => void) {
  listeners.add(notify);
  return () => { listeners.delete(notify); };
}

const aliases: Record<string, string> = { flood_river: "river", flood_coast: "coast", wildfire: "fire", hot_days: "heat" };

function validBounds(bbox: unknown): bbox is SaveCityScene["bbox"] {
  if (!Array.isArray(bbox) || bbox.length !== 4 || !bbox.every(Number.isFinite)) return false;
  const [west, south, east, north] = bbox;
  return west >= -180 && east <= 180 && south >= -90 && north <= 90 && west <= east && south <= north;
}

function frameBounds([west, south, east, north]: SaveCityScene["bbox"]): MapView {
  const latitude = (south + north) / 2;
  const scale = Math.cos(latitude * Math.PI / 180);
  const span = Math.max(east - west, (north - south) / Math.max(0.08, scale), 0.0025);
  const zoom = Math.min(17.5, Math.max(1, Math.log2(360 * 530 / (512 * span))));
  return { longitude: (west + east) / 2, latitude, zoom, pitch: 23, bearing: 0 };
}

function envelope(scenes: SaveCityScene[]): SaveCityScene["bbox"] {
  return scenes.reduce<SaveCityScene["bbox"]>(
    ([west, south, east, north], { bbox: [w, s, e, n] }) => [Math.min(west, w), Math.min(south, s), Math.max(east, e), Math.max(north, n)],
    [180, 90, -180, -90],
  );
}

export function playableScenes(run: SaveCityRun | null | undefined): SaveCityScene[] {
  if (run?.status !== "completed" || !run.manifest?.proposal_commit || !run.manifest.baseline_commit) return [];
  const seen = new Set<string>();
  return run.manifest.scenes.filter((scene) => {
    if (!scene.id || seen.has(scene.id) || !scene.title || !validBounds(scene.bbox)) return false;
    if (scene.features?.type !== "FeatureCollection" || !Array.isArray(scene.features.features)) return false;
    seen.add(scene.id);
    return true;
  });
}

function makeTour(scenes: SaveCityScene[], boundary: unknown, grids: readonly string[], flight: FlightHints = {}) {
  const supported = new Set(twin.controls()
    .filter((control) => (control.group ?? "worst") === "worst" && (control.grid ? grids.includes(control.grid) : control.id === "heat" && grids.includes("hot_days")))
    .map((control) => control.id));
  const scenesForPlayer: TourScene[] = scenes.map((scene, index) => {
    const chosen = (scene.on ?? []).map((id) => aliases[id] ?? id).filter((id) => supported.has(id));
    const on = Object.fromEntries([...supported].map((id) => [id, chosen.includes(id)]));
    const caption = scene.caption || scene.title;
    return {
      id: scene.id,
      title: scene.title,
      view: frameBounds(scene.bbox),
      duration_s: flight[scene.id]?.duration_s ?? (index === scenes.length - 1 ? 12 : 9),
      move_s: 6,
      caption,
      set: { mode: "today", all: false, on },
      steps: scene.mode !== "today" ? [{ at_s: flight[scene.id]?.reveal_s ?? 5.5, caption }] : [],
    };
  });
  if (scenes[0].mode !== "today" || scenes[0].features.features.length) {
    const opening = frameBounds(validBounds(boundary) ? boundary : envelope(scenes));
    scenesForPlayer.unshift({
      id: "_save_city_opening",
      title: "City today",
      view: { ...opening, pitch: 18 },
      duration_s: 5,
      caption: "The city as it stands today.",
      set: { mode: "today", all: false },
    });
  }
  const camera: CameraPlan = {
    default: { in: "move", in_s: 6 },
    scenes: Object.fromEntries(Object.entries(flight).flatMap(([id, hint]) =>
      hint.in ? [[id, { in: hint.in, ...(hint.in_s ? { in_s: hint.in_s } : {}) }]] : [])),
  };
  return createTour({ scenes: scenesForPlayer }, camera);
}

export function changeMode(changes: CityChanges, state: TourState = changes.tour.get()): Mode {
  if (changes.comparison) return changes.comparison;
  const index = changes.scenes.findIndex((item) => item.id === state.scene);
  if (index < 0 || changes.scenes[index].mode === "today") return "today";
  const alreadyRevealed = index > 0 && changes.scenes.slice(0, index).some((scene) => scene.mode !== "today");
  return alreadyRevealed || state.caption?.step != null ? "plan" : "today";
}

const FEATURE_METRICS = [
  ["residents_connected", "Residents connected in the model", ""],
  ["largest_component_before", "Residents in the largest component before", ""],
  ["exposed_m", "Length exposed", "m"],
  ["grid_resolution_m", "Grid resolution", "m"],
  ["residents_with_modeled_walk", "Residents gaining a modeled walk", ""],
  ["walk_limit_m", "Walking limit", "m"],
];

export function sceneEvidence(scene: SaveCityScene, reason?: string): Card {
  const single = scene.features.features.length === 1 ? scene.features.features[0].properties : null;
  const receipt = scene.receipt_ids?.[0];
  const rows = FEATURE_METRICS.flatMap(([key, label, unit]) => {
    const value = single?.[key];
    return receipt && typeof value === "number" && Number.isFinite(value) ? [{ label, value, unit, receipt }] : [];
  });
  return {
    title: scene.title,
    kicker: "Proposal evidence",
    lead: scene.caption,
    rows: [...rows, ...(scene.receipt_ids?.map((id) => ({ label: "Evidence receipt", value: id, receipt: id })) ?? [])],
    note: reason ?? (scene.receipt_ids?.length ? undefined : "Receipts unavailable for this scene."),
  };
}

export function openChanges(run: SaveCityRun, boundary: unknown, grids: readonly string[], sceneId?: string, flight?: FlightHints) {
  const scenes = playableScenes(run);
  if (!scenes.length || !run.manifest) return;
  const commit = run.manifest.proposal_commit;
  const current = currentChanges(run.project_id);
  if (!current) (shared.tour as { pause?(): void } | undefined)?.pause?.();
  const tour = current?.commit === commit && current.runId === run.id ? current.tour : makeTour(scenes, boundary, grids, flight);
  const reasons = Object.fromEntries(run.steps.flatMap((step) => step.reason ? [[step.key, step.reason]] : []));
  const next: CityChanges = { project: run.project_id, runId: run.id, commit, scenes, tour, comparison: null, reasons };
  twin.select(null);
  twin.set({ mode: "today", plan: 0, on: Object.fromEntries(twin.controls().map(({ id }) => [id, false])) }, { instant: true });
  if (sceneId) {
    const scene = scenes.find((item) => item.id === sceneId);
    if (!scene) return;
    tour.showEnd(sceneId);
    twin.select(sceneEvidence(scene, reasons[scene.id]));
  } else {
    tour.start(0, { own: true });
  }
  publish(next);
}

export function compareChanges(project: string, mode: Mode) {
  const changes = currentChanges(project);
  if (!changes) return;
  changes.tour.pause();
  // Selecting Plan before the first change should still allow the complete proposal to be compared.
  publish({ ...changes, comparison: mode });
}

export function resumeChanges(project: string, index?: number) {
  const changes = currentChanges(project);
  if (!changes) return;
  if (twin.get().selection) twin.select(null);
  if (changes.comparison) publish({ ...changes, comparison: null });
  if (index !== undefined) changes.tour.go(index);
  else changes.tour.toggle();
}

export function clearChanges(project: string) {
  if (!currentChanges(project)) return;
  publish(null);
  mapView.release();
  twin.select(null);
}
