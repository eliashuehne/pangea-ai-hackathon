// The flight: plays the scenes of tour.json in this scene. Carried over from twin/src/tour.js (branch twin).
// Format of the scenes, keys and recording URLs: README.md in this folder. Contract with the core: ../core/README.md.
//
// How the camera moves
//   Every scene has a path: the camera drifts at constant speed from `view` to `end` over the scene's
//   duration. camera.json says how the camera gets onto that path when the scene starts:
//     "dissolve"  the scene starts on its own path, and the last picture of the scene before fades out over it
//     "wipe"      as "dissolve", but the last picture leaves from left to right behind a thin line: a before and
//                 after of the same view
//     "cut"       the scene starts on its own path
//     "move"      the camera blends from where it is, and from how fast it was moving, onto the path over
//                 the scene's `move_s`
//   A jump with a key or a click is always a dissolve.
//   A scene can also give its path as `keys` (several views with their times) and `tracks` (playback values
//   by the scene's clock): the shots of the film are written that way.
//
// Time
//   The flight has one time source: the dt that Tour.tsx passes from the frame loop, the same dt the store
//   steps with. It starts no timer and counts no frames, so a recorder that sets the page clock records the
//   flight at the right speed. dt is capped at a quarter of a second like the store's clock, so below four
//   frames per second the flight runs longer than scripted.

import { shared } from "../core/expose";
import { twin, type Card } from "../core/store";
import { view, type MapView } from "../core/view";
import type { CaptionSource } from "./captions";
import type { MoveFlow } from "../layers/moves/model";
import { stateFor, stepPatch, type SceneSet } from "./sceneState";

// ---------------------------------------------------------------- display and timing assumptions
const DEFAULT_MOVE_S = 4; // blend onto a scene's path when the scene gives no move_s
const REJOIN_S = 2.5; // blend back onto the path after the user moved the camera by hand
const RESUME_S = 1.2; // soft start after a pause without a camera change
const MOMENTUM_S = 1.5; // how long the previous camera motion carries into a blend
const COAST_S = 4; // after a scene's end, pan and zoom fade out over this time; the orbit goes on
export const LEAD_S = 1; // default wait on the start frame before ?autoplay=1 or ?play=1 begins (?lead=<s>)
const MAX_VELOCITY_GAP_S = 1.5; // frames further apart than this give no camera velocity
const DEFAULT_REFERENCE_WIDTH_PX = 1024; // window width the scene cameras were framed at, unless tour.json says otherwise
const ZOOM_FIT_MIN = -1; // limits of the zoom correction for narrow and wide windows
const ZOOM_FIT_MAX = 1.6;
const LOG_LIMIT = 200;
const MAX_DT_S = 0.25; // the cap of the store's clock (core/store.ts), so scene time and playback stay together
const DISSOLVE_S = 0.8; // length of a dissolve when camera.json gives none
const JUMP_DISSOLVE_S = 0.6; // length of the dissolve of a jump when camera.json gives none
const ARM_S = 0.3; // how long before a dissolve the picture is copied after every frame
const PUSH = 0.02; // the outgoing picture grows by this share while it fades, so it does not read as a frozen frame

const VIEW_KEYS = ["longitude", "latitude", "zoom", "pitch", "bearing"] as const;

const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
const smooth = (t: number) => t * t * (3 - 2 * t);
const ease = (t: number) => t * t * t * (t * (t * 6 - 15) + 10); // smootherstep: speed and acceleration are zero at both ends
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const wrap180 = (d: number) => ((((d + 180) % 360) + 360) % 360) - 180;
const clock = (s: number) => {
  const v = Math.max(0, Math.round(s));
  return `${Math.floor(v / 60)}:${String(v % 60).padStart(2, "0")}`;
};
const zeroVelocity = (): MapView => ({ longitude: 0, latitude: 0, zoom: 0, pitch: 0, bearing: 0 });

// ---------------------------------------------------------------- the files

/** A scripted click: `true` clicks the middle of the screen, a point clicks there; `layer` names who may answer. */
export type Pick = true | { longitude: number; latitude: number; layer?: string };

export interface TourStep extends CaptionSource {
  at_s?: number;
  set?: SceneSet | null;
  pick?: Pick;
  /** `null` closes the card a pick opened. */
  select?: null;
}

/** One scene of tour.json. */
export interface TourScene extends CaptionSource {
  id: string;
  chapter?: string;
  title?: string;
  duration_s: number;
  move_s?: number;
  view: MapView;
  end?: Partial<MapView>;
  set?: SceneSet | null;
  steps?: TourStep[];
  /** The moves of residents this scene tells. The layer "moves" draws them while the scene is on. */
  moves?: MoveFlow[];
}

export interface TourFile {
  /** The way into each scene, when the list carries it itself (otherwise a file next to the list). */
  camera?: CameraPlan;
  target_s?: number;
  reference_width_px?: number;
  /** Plays the whole list this many times as fast as its seconds say, layers included (default 1). */
  rate?: number;
  chapters?: { id: string; title: string }[];
  scenes: TourScene[];
}

export type Transition = "move" | "cut" | "dissolve" | "wipe";

/** A dissolve and a wipe both lay the last picture of the scene before over the new one. */
const veiled = (way: Transition | undefined) => way === "dissolve" || way === "wipe";

/** A view the camera passes at `t` seconds into the scene. It lists only what changes against the view before. */
export interface CameraKey extends Partial<MapView> {
  t: number;
  /** Scales the speed of the camera at this key: 0 makes it stand for a moment, 1 (default) passes through. */
  speed?: number;
}

/** How the camera gets into one scene, and optionally its path and playback values. */
export interface SceneCamera {
  in?: Transition;
  in_s?: number;
  /** Camera values that replace those of the scene list for this scene. */
  view?: Partial<MapView>;
  end?: Partial<MapView>;
  /** Switches whose playback starts again from zero when the scene starts, if the scene has them on. */
  replay?: string[];
  /**
   * The path through several views, in place of the drift from `view` to `end`. The camera passes every key at
   * its time on a smooth curve. `start_speed` and `end_speed` scale the speed at the two ends: 1 keeps moving
   * (a cut on the move), 0 starts from rest or comes to rest.
   */
  keys?: CameraKey[];
  start_speed?: number;
  end_speed?: number;
  /**
   * Playback values the scene sets by its own clock, in place of the store's own rise: per switch id, or
   * "plan" for the plan share, a list of [seconds, value]. Between two entries the value changes evenly.
   */
  tracks?: Record<string, [number, number][]>;
}

/** camera.json: the way into each scene. Everything is optional; without it a scene is entered as `move_s` says. */
export interface CameraPlan {
  default?: { in?: Transition; in_s?: number };
  /** Length of the dissolve of a jump with a key or a click. */
  jump_s?: number;
  scenes?: Record<string, SceneCamera>;
}

/** A scene as the flight plays it. */
export interface Scene extends TourScene {
  index: number;
  /** The end of the camera path, complete. */
  endView: MapView;
  /** Change of the view per second at the end of the path. The camera coasts on with it after the scene. */
  endVel: MapView;
  /** The path through several views with the speed at each, or null for the even drift from view to end. */
  path: { t: number; v: MapView; m: MapView }[] | null;
  tracks: { id: string; points: [number, number][] }[];
  /** Seconds of the blend onto the path with the transition "move". */
  move: number;
  in: Transition;
  in_s: number;
  replay: string[];
  /** Sorted by `at_s`. */
  steps: TourStep[];
  /** Seconds of the flight before this scene. */
  offset: number;
}

/** A layer that answers scripted clicks publishes a function under `shared.pickers[<its id>]`. */
export type Picker = (at: { longitude: number; latitude: number }) => Card | null | undefined;

export type Phase = "idle" | "run" | "paused";

/** What the surface needs to draw the flight. Changes on discrete events, not every frame. */
export interface TourState {
  /** "idle": no scene yet. "run": the clock runs. "paused". */
  phase: Phase;
  /** True: the next scene starts by itself. False: a scene holds at its end until a key. */
  auto: boolean;
  /** True while one scene plays alone (?scene=<id>&play=1). */
  single: boolean;
  /** The scene is over and waits. */
  holding: boolean;
  index: number;
  scene: string | null;
  /** Which text shows: a scene, or a step of it (index into scene.steps). Null: none. */
  caption: { scene: number; step: number | null } | null;
  /** The user moved the camera by hand since the flight last held it. */
  userMoved: boolean;
}

export interface TourEvent {
  type: string;
  scene: string | null;
  at_ms: number;
  [key: string]: unknown;
}

/** What one frame asks of the page: how strongly the copied picture covers the scene, and whether to copy this frame. */
export interface FrameOut {
  /** Opacity of the copied picture, 0 to 1. */
  veil: number;
  /** Scale of the copied picture. */
  push: number;
  /** True: copy the picture after this frame is drawn, then call copied(). */
  arm: boolean;
  /** True while the copied picture leaves as a wipe: `veil` is then the share of the width it still covers. */
  wipe: boolean;
}

interface Anchor {
  cam: MapView;
  vel: MapView;
  t0: number;
  blend_s: number;
}

interface EnterOptions {
  /** Seconds the scene has already run (the rest of the frame that ended the scene before). */
  carry?: number;
  /** The camera was at the anchor this long ago, so the first frame already moves. */
  age?: number;
  cam?: MapView | null;
  vel?: MapView | null;
  /** Replaces the scene's own transition (a jump). */
  how?: Transition;
  in_s?: number;
}

export function createTour(file: TourFile, plan: CameraPlan = {}) {
  const problems: string[] = [];

  // ---------------------------------------------------------------- scenes
  const scenes: Scene[] = [];
  let offset = 0;
  (file.scenes ?? []).forEach((raw, i) => {
    const own = plan.scenes?.[raw?.id] ?? {};
    const start = { ...raw?.view, ...own.view } as MapView;
    const ok = !!raw && !!raw.id && !!raw.view && VIEW_KEYS.every((k) => Number.isFinite(start[k])) && raw.duration_s > 0;
    if (!ok) {
      problems.push(`scene ${i + 1} needs id, duration_s and a full view`);
      return;
    }
    const endView = { ...start };
    for (const k of VIEW_KEYS) {
      const v = own.end?.[k] ?? raw.end?.[k];
      if (typeof v === "number" && Number.isFinite(v)) endView[k] = v;
    }
    const D = raw.duration_s;
    // A path through several views: every key starts from the view before it.
    let path: Scene["path"] = null;
    if (own.keys?.length) {
      const points: { t: number; v: MapView; speed?: number }[] = [{ t: 0, v: start }];
      for (const key of [...own.keys].sort((a, b) => a.t - b.t)) {
        const v = { ...points[points.length - 1].v };
        for (const k of VIEW_KEYS) if (typeof key[k] === "number" && Number.isFinite(key[k])) v[k] = key[k] as number;
        const t = Math.max(0, Math.min(D, key.t));
        if (t <= points[points.length - 1].t) points[points.length - 1] = { t: points[points.length - 1].t, v, speed: key.speed };
        else points.push({ t, v, speed: key.speed });
      }
      if (points[points.length - 1].t < D) points.push({ t: D, v: { ...points[points.length - 1].v } });
      const n = points.length - 1;
      path = points.map((p, j) => {
        const a = points[Math.max(0, j - 1)];
        const b = points[Math.min(n, j + 1)];
        const scale = p.speed ?? (j === 0 ? (own.start_speed ?? 1) : j === n ? (own.end_speed ?? 1) : 1);
        const m = zeroVelocity();
        for (const k of VIEW_KEYS) m[k] = (scale * (b.v[k] - a.v[k])) / Math.max(1e-6, b.t - a.t);
        return { t: p.t, v: p.v, m };
      });
      for (const k of VIEW_KEYS) endView[k] = points[n].v[k];
    }
    const endVel = zeroVelocity();
    for (const k of VIEW_KEYS) endVel[k] = path ? path[path.length - 1].m[k] : (endView[k] - start[k]) / D;
    const move = Math.min(raw.duration_s, Math.max(0, raw.move_s ?? DEFAULT_MOVE_S));
    let how: Transition = own.in ?? plan.default?.in ?? "move";
    if (how === "move" && move <= 0) how = "cut";
    scenes.push({
      ...raw,
      index: scenes.length,
      view: start,
      endView,
      endVel,
      path,
      tracks: Object.entries(own.tracks ?? {})
        .map(([id, points]) => ({ id, points: [...points].sort((a, b) => a[0] - b[0]) }))
        .filter((track) => track.points.length > 0),
      move,
      in: how,
      in_s: Math.min(raw.duration_s, Math.max(0, own.in_s ?? plan.default?.in_s ?? DISSOLVE_S)),
      replay: own.replay ?? [],
      steps: [...(raw.steps ?? [])].sort((a, b) => (a.at_s ?? 0) - (b.at_s ?? 0)),
      offset,
    });
    offset += raw.duration_s;
  });
  const total = offset;
  if (Number.isFinite(file.target_s) && scenes.length && Math.abs(total - (file.target_s as number)) > 0.01) {
    problems.push(`the scenes add up to ${clock(total)}, the target is ${clock(file.target_s as number)}`);
  }
  const jumpS = Math.max(0, plan.jump_s ?? JUMP_DISSOLVE_S);
  const last = scenes.length - 1;

  // ---------------------------------------------------------------- state of the flight
  let phase: Phase = "idle";
  let auto = false;
  let single = false;
  let index = -1;
  let sceneT = 0; // seconds into the current scene
  let fired = 0; // how many steps of the current scene have run
  let anchor: Anchor | null = null; // where the blend onto the scene's path starts
  let lastSet: MapView | null = null; // the camera this module set last (bearing not wrapped)
  let holdsCamera = false; // true while the view of the scene is the one this module set
  let velocity = zeroVelocity();
  let userMoved = false;
  let openedCard = false;
  let endAnnounced = false;
  let pending: { left: number; index: number; begin: () => void } | null = null; // the wait on the start frame, counted in dt
  const rate = Number(file.rate) > 0 ? Number(file.rate) : 1; // scene seconds per real second
  let cued = false; // true after cue(): the start frame is shown, the scene has not begun
  let caption: TourState["caption"] = null;
  let lastWidth = 0;
  // dissolve
  let veilS = 0; // length of the dissolve that runs from the start of the current scene, 0: none
  let veilWipe = false; // the veil leaves as a wipe from left to right, not by fading
  let haveCopy = false; // the page holds a copy of the picture
  let later: (() => void) | null = null; // an entry that waits until the picture is copied
  let laterFrames = 0;
  const log: TourEvent[] = [];

  // ---------------------------------------------------------------- for the surface
  const build = (): TourState => ({
    phase,
    auto,
    single,
    holding: holding(),
    index,
    scene: index >= 0 ? scenes[index].id : null,
    caption,
    userMoved,
  });
  let snapshot: TourState = { phase, auto, single, holding: false, index, scene: null, caption, userMoved };
  const listeners = new Set<() => void>();
  const frameListeners = new Set<() => void>();
  function notify() {
    snapshot = build();
    for (const fn of listeners) fn();
  }

  function emit(type: string, extra: Record<string, unknown> = {}) {
    const detail: TourEvent = { type, scene: index >= 0 ? scenes[index].id : null, at_ms: performance.now(), ...extra }; // a stamp for the log only
    log.push(detail);
    if (log.length > LOG_LIMIT) log.shift();
    if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("twin:tour", { detail }));
  }

  // ---------------------------------------------------------------- what a scene switches on
  function applyScene(i: number, withSteps: boolean, instant: boolean) {
    freePlan();
    twin.set(stateFor(scenes, i, withSteps, twin.controls()), { instant });
  }

  /** Starts the playback of the scene's `replay` switches again from zero. */
  function replay(s: Scene) {
    const on = twin.get().on;
    const ids = s.replay.filter((id) => on[id]);
    if (!ids.length) return;
    twin.set({ progress: Object.fromEntries(ids.map((id) => [id, 0])) });
    twin.set({ on: Object.fromEntries(ids.map((id) => [id, true])) });
  }

  function lastCaption(i: number): TourState["caption"] {
    const steps = scenes[i].steps;
    for (let k = steps.length - 1; k >= 0; k--) if (steps[k].caption !== undefined) return { scene: i, step: k };
    return { scene: i, step: null };
  }

  // ---------------------------------------------------------------- clicking for the audience
  function pickAt(where: Pick) {
    const pickers = (shared.pickers ?? {}) as Record<string, Picker>;
    const now = view.get();
    const at = where === true ? now : where;
    if (!at) return;
    const only = where === true ? undefined : where.layer;
    for (const [id, fn] of Object.entries(pickers)) {
      if (only && id !== only) continue;
      const card = fn({ longitude: at.longitude, latitude: at.latitude });
      if (card) {
        openedCard = true;
        twin.select(card);
        return;
      }
    }
  }

  function closeCard() {
    if (openedCard) twin.select(null);
    openedCard = false;
  }

  function runStep(k: number) {
    const p = scenes[index].steps[k];
    if (p.set) {
      twin.set(stepPatch(p.set, twin.controls()));
      setTracks(scenes[index], sceneT, true); // a switch set by hand goes back to the store's own rise; the tracks take it again
    }
    if (p.caption !== undefined) {
      caption = { scene: index, step: k };
      notify();
    }
    if (p.pick) pickAt(p.pick);
    if (p.select === null) closeCard();
    emit("step", { step: k });
  }

  function fireSteps(t: number) {
    const steps = scenes[index].steps;
    while (fired < steps.length && (steps[fired].at_s ?? 0) <= t) runStep(fired++);
  }

  // ---------------------------------------------------------------- camera
  /** The scene's own path: constant drift from view to end, then a fading coast and a continuing orbit. */
  function pathAt(s: Scene, t: number): MapView {
    const out = zeroVelocity();
    const D = s.duration_s;
    if (t > D) {
      const x = t - D;
      const coast = COAST_S * (1 - Math.exp(-x / COAST_S));
      for (const k of VIEW_KEYS) out[k] = s.endView[k] + s.endVel[k] * (k === "bearing" ? x : coast);
      return out;
    }
    if (!s.path) {
      for (const k of VIEW_KEYS) out[k] = lerp(s.view[k], s.endView[k], t / D);
      return out;
    }
    // Between two keys: the cubic curve that passes both with their speeds.
    let j = 0;
    while (j < s.path.length - 2 && t > s.path[j + 1].t) j++;
    const a = s.path[j];
    const b = s.path[j + 1];
    const h = b.t - a.t;
    const u = clamp01((t - a.t) / h);
    const u2 = u * u;
    const u3 = u2 * u;
    for (const k of VIEW_KEYS) {
      out[k] = (2 * u3 - 3 * u2 + 1) * a.v[k] + (u3 - 2 * u2 + u) * h * a.m[k] + (-2 * u3 + 3 * u2) * b.v[k] + (u3 - u2) * h * b.m[k];
    }
    return out;
  }

  const endVelocity = (s: Scene): MapView => ({ ...s.endVel });

  // ---------------------------------------------------------------- playback values a scene sets itself
  let planHeld = false; // the plan share is held by a track

  function trackValue(points: [number, number][], t: number) {
    if (t <= points[0][0]) return points[0][1];
    for (let j = 1; j < points.length; j++) {
      if (t <= points[j][0]) return lerp(points[j - 1][1], points[j][1], (t - points[j - 1][0]) / Math.max(1e-6, points[j][0] - points[j - 1][0]));
    }
    return points[points.length - 1][1];
  }

  /**
   * Sets the tracks of a scene for the time t. `take` hands the values to the store with twin.set, which
   * stops the store's own rise for them. After that the values are written in place every frame, as the
   * store does itself, so no component re-renders for it.
   */
  function setTracks(s: Scene, t: number, take: boolean) {
    if (!s.tracks.length) return;
    const known = new Set(twin.controls().map((c) => c.id));
    const tracks = s.tracks.filter((track) => track.id === "plan" || known.has(track.id));
    if (take) {
      const progress: Record<string, number> = {};
      let plan: number | undefined;
      for (const track of tracks) {
        if (track.id === "plan") plan = trackValue(track.points, t);
        else progress[track.id] = trackValue(track.points, t);
      }
      if (plan !== undefined) planHeld = true;
      twin.set(plan === undefined ? { progress } : { progress, plan });
      return;
    }
    const state = twin.get();
    for (const track of tracks) {
      const v = clamp01(trackValue(track.points, t));
      if (track.id === "plan") state.plan = v;
      else state.progress[track.id] = v;
    }
  }

  /** Gives the plan share back to the store after a scene held it. The store frees it when the mode changes. */
  function freePlan() {
    if (!planHeld) return;
    planHeld = false;
    const mode = twin.get().mode;
    twin.set({ mode: mode === "plan" ? "today" : "plan" });
    twin.set({ mode });
  }

  function setAnchor(cam: MapView, vel: MapView | null, blend_s: number) {
    const target = pathAt(scenes[index], sceneT);
    const from = { ...cam };
    from.bearing = target.bearing + wrap180(from.bearing - target.bearing); // turn the short way
    const made: Anchor = { cam: from, vel: { ...(vel ?? zeroVelocity()) }, t0: sceneT, blend_s };
    anchor = made;
    return made;
  }

  function cameraAt(t: number): MapView {
    const target = pathAt(scenes[index], t);
    const a = anchor;
    const x = a ? t - a.t0 : Infinity;
    if (!a || x >= a.blend_s) return target;
    const e = ease(clamp01(x / a.blend_s));
    const carried = MOMENTUM_S * (1 - Math.exp(-x / MOMENTUM_S));
    const from = zeroVelocity();
    for (const k of VIEW_KEYS) from[k] = a.cam[k] + a.vel[k] * carried;
    // Pan faster while zoomed out, so the ground moves evenly across the screen.
    const dz = target.zoom - from.zoom;
    const w = Math.abs(dz) < 0.02 ? e : (1 - Math.pow(2, -dz * e)) / (1 - Math.pow(2, -dz));
    return {
      longitude: lerp(from.longitude, target.longitude, w),
      latitude: lerp(from.latitude, target.latitude, w),
      zoom: lerp(from.zoom, target.zoom, e),
      pitch: lerp(from.pitch, target.pitch, e),
      bearing: lerp(from.bearing, target.bearing, e),
    };
  }

  // The same zoom level shows twice as much ground in a window twice as wide. The scenes are framed at a
  // reference width; the flight adds the difference, so a scene shows the same stretch of the city from
  // left to right on a laptop, a projector and in the film.
  const referenceWidth = Number(file.reference_width_px) || DEFAULT_REFERENCE_WIDTH_PX;
  function zoomFit() {
    const w = typeof window !== "undefined" ? window.innerWidth : 0;
    if (!(w > 0)) return 0;
    return Math.max(ZOOM_FIT_MIN, Math.min(ZOOM_FIT_MAX, Math.log2(w / referenceWidth)));
  }
  /** The camera as the scenes count it: the real zoom minus the correction for the window width. */
  function currentCam(): MapView | null {
    const v = view.get();
    return v ? { ...v, zoom: v.zoom - zoomFit() } : null;
  }

  function putCamera(cam: MapView, dt: number) {
    if (lastSet && dt > 0 && dt < MAX_VELOCITY_GAP_S) {
      const prev = lastSet;
      velocity = zeroVelocity();
      for (const k of VIEW_KEYS) velocity[k] = (cam[k] - prev[k]) / dt;
    } else if (dt !== 0) velocity = zeroVelocity();
    lastSet = cam;
    holdsCamera = true;
    view.set({ ...cam, zoom: cam.zoom + zoomFit(), bearing: wrap180(cam.bearing) });
  }

  // ---------------------------------------------------------------- moving between scenes
  function holding() {
    return index >= 0 && sceneT >= scenes[index].duration_s;
  }

  /** Runs `fn` once the page holds a copy of the picture, so a dissolve has something to fade out. */
  function whenCopied(fn: () => void) {
    if (haveCopy) return fn();
    later = fn;
    laterFrames = 0;
  }

  /** Start scene i. */
  function enter(i: number, { carry = 0, age = 0, cam = null, vel = null, how, in_s }: EnterOptions = {}) {
    closeCard();
    index = i;
    const s = scenes[i];
    sceneT = carry;
    fired = 0;
    endAnnounced = false;
    applyScene(i, false, false);
    replay(s);
    setTracks(s, sceneT, true);
    caption = { scene: i, step: null };
    const way = how ?? s.in;
    anchor = null;
    if (way === "move") {
      const from = cam ?? currentCam();
      if (from) setAnchor(from, vel ?? velocity, s.move).t0 -= age;
    }
    veilS = veiled(way) && haveCopy ? Math.min(s.duration_s, in_s ?? s.in_s) : 0;
    veilWipe = way === "wipe";
    lastSet = null;
    cued = false;
    userMoved = false;
    emit("scene", { index: i, in: way });
    notify();
  }

  function run() {
    phase = "run";
    notify();
  }

  /** Jump to scene i: the state the flight has when it reaches the scene, shown with a dissolve. */
  function go(i: number) {
    if (!scenes.length) return;
    pending = null;
    single = false;
    const to = Math.max(0, Math.min(last, i));
    whenCopied(() => {
      closeCard();
      // everything the scenes before have switched, with its playback at the end
      if (to > 0) applyScene(to - 1, true, true);
      else applyScene(0, false, true);
      if (to > 0) setTracks(scenes[to - 1], scenes[to - 1].duration_s, true);
      enter(to, { how: "dissolve", in_s: jumpS });
      run();
    });
  }

  /** Cut to the first frame of scene i: the end of the scene before it. Does not start the clock. */
  function cue(i: number) {
    pending = null;
    later = null;
    closeCard();
    const prev = i > 0 ? scenes[i - 1] : null;
    if (prev) applyScene(i - 1, true, true);
    else applyScene(i, false, true);
    if (prev) setTracks(prev, prev.duration_s, true);
    const cam = prev ? { ...prev.endView } : { ...scenes[i].view };
    velocity = prev ? endVelocity(prev) : zeroVelocity();
    lastSet = null;
    putCamera(cam, 0);
    index = i;
    sceneT = 0;
    fired = 0;
    endAnnounced = false;
    anchor = null;
    veilS = 0;
    cued = true;
    userMoved = false;
    phase = "paused";
    caption = prev ? lastCaption(i - 1) : null;
    notify();
    return { cam, vel: velocity };
  }

  /**
   * Cut to the first frame of scene i as a shot of its own: its own camera, its own switches, and everything
   * the scene itself starts still at zero. Does not start the clock.
   */
  function cueOwn(i: number, from = 0) {
    pending = null;
    later = null;
    closeCard();
    const s = scenes[i];
    applyScene(i, false, true);
    const known = new Set(twin.controls().map((c) => c.id));
    const started = Object.entries(s.set?.on ?? {}).filter(([id, on]) => on && known.has(id));
    if (started.length) twin.set({ progress: Object.fromEntries(started.map(([id]) => [id, 0])) });
    // A start inside the scene: everything its steps have switched until then, settled.
    for (const p of s.steps) if (p.set && (p.at_s ?? 0) <= from) twin.set(stepPatch(p.set, twin.controls()), { instant: true });
    setTracks(s, from, true);
    const cam = pathAt(s, from);
    velocity = zeroVelocity();
    lastSet = null;
    putCamera(cam, 0);
    index = i;
    sceneT = from;
    fired = 0;
    endAnnounced = false;
    anchor = null;
    veilS = 0;
    cued = true;
    userMoved = false;
    phase = "paused";
    caption = null;
    notify();
    return { cam, vel: velocity };
  }

  /**
   * Play from scene i exactly as the full flight would reach it. With `own` the scene is a shot of its own:
   * it starts from its own first frame, not from the end of the scene before it, or `from_s` seconds into it
   * with everything as it stands at that time (for a take of one stretch of a long shot).
   */
  function start(i: number, { only = false, lead_s = 0, own = false, from_s = 0 }: { only?: boolean; lead_s?: number; own?: boolean; from_s?: number } = {}) {
    if (!scenes.length) return;
    const at = own ? Math.max(0, Math.min(scenes[i].duration_s, from_s)) : 0;
    const from = own ? cueOwn(i, at) : cue(i);
    const begin = () => {
      const play = () => {
        single = only;
        auto = !only;
        enter(i, { cam: from.cam, vel: from.vel, how: own ? "cut" : undefined, carry: at });
        run();
        emit("start", { only });
      };
      if (!own && veiled(scenes[i].in)) whenCopied(play);
      else play();
    };
    if (lead_s > 0) pending = { left: lead_s, index: i, begin };
    else begin();
  }

  /** Open scene i in its end state. */
  function showEnd(i: number) {
    pending = null;
    later = null;
    closeCard();
    const s = scenes[i];
    index = i;
    sceneT = s.duration_s;
    fired = s.steps.length;
    endAnnounced = true;
    anchor = null;
    veilS = 0;
    cued = false;
    single = false;
    userMoved = false;
    phase = "paused";
    applyScene(i, true, true);
    setTracks(s, s.duration_s, true);
    velocity = zeroVelocity();
    lastSet = null;
    putCamera({ ...s.endView }, 0);
    caption = lastCaption(i);
    notify();
  }

  function pause(byHand = false) {
    if (phase !== "run") return;
    phase = "paused";
    velocity = zeroVelocity();
    emit("pause", { byHand });
    notify();
  }

  function resume() {
    if (index < 0) return start(0);
    auto = true;
    single = false;
    if (cued) {
      const i = index;
      const from = { cam: lastSet ?? currentCam(), vel: velocity };
      const play = () => {
        enter(i, from);
        run();
        emit("start", { only: false });
      };
      if (veiled(scenes[i].in)) whenCopied(play);
      else play();
      return;
    }
    lastSet = null;
    const cam = currentCam();
    if (cam) setAnchor(cam, zeroVelocity(), userMoved ? REJOIN_S : RESUME_S);
    userMoved = false;
    run();
    emit("resume");
  }

  function toggle() {
    pending = null;
    if (!scenes.length) return;
    if (phase === "run" && holding()) {
      // The scene is over and waits: Space continues the flight, or starts it again after the last scene.
      auto = true;
      single = false;
      if (index >= last) return start(0);
      const i = index + 1;
      const play = () => {
        enter(i);
        run();
      };
      if (veiled(scenes[i].in)) whenCopied(play);
      else play();
      return;
    }
    if (phase === "run") pause();
    else resume();
  }

  const next = () => (index < last ? go(index + 1) : undefined);
  const prev = () => go(Math.max(0, index - 1));

  function restart() {
    if (!scenes.length) return;
    auto = false;
    single = false;
    cue(0);
    caption = { scene: 0, step: null };
    emit("restart");
    notify();
  }

  function chapterStep(dir: number) {
    if (index < 0) return go(0);
    const cur = scenes[index].chapter;
    if (dir > 0) {
      const i = scenes.findIndex((s, k) => k > index && s.chapter !== cur);
      if (i >= 0) go(i);
      return;
    }
    let i = index;
    while (i > 0 && scenes[i - 1].chapter === cur) i--; // first scene of this chapter
    if (i === index && i > 0) {
      const before = scenes[i - 1].chapter;
      i--;
      while (i > 0 && scenes[i - 1].chapter === before) i--;
    }
    go(i);
  }

  // ---------------------------------------------------------------- frame
  /** One frame. Call it once per drawn frame, before the camera rig, with the frame's dt in seconds. */
  function frame(frameDt: number): FrameOut {
    const dt = Math.min(MAX_DT_S, Math.max(0, Number(frameDt) || 0)) * rate;

    // The scene gave the camera back: the user grabbed it, or a "fly to" of the surface began.
    if (holdsCamera && view.scripted() === null) {
      holdsCamera = false;
      lastSet = null;
      const first = !userMoved;
      userMoved = true;
      if (phase === "run") pause(true);
      else if (first) notify();
    }
    // A standing frame (start frame, end state, pause) is framed again when the window changes size.
    const width = typeof window !== "undefined" ? window.innerWidth : 0;
    if (width !== lastWidth) {
      lastWidth = width;
      if (phase !== "run" && lastSet && holdsCamera) putCamera(lastSet, 0);
    }

    if (later && (haveCopy || ++laterFrames >= 3)) {
      const fn = later;
      later = null;
      fn();
    }

    if (pending) {
      pending.left -= dt;
      if (pending.left <= 0) {
        const { begin } = pending;
        pending = null;
        begin();
      }
    } else if (phase === "run" && index >= 0) {
      sceneT += dt;
      for (let guard = scenes.length; guard >= 0; guard--) {
        const s = scenes[index];
        if (sceneT < s.duration_s) break;
        if (auto && !single && index < last) {
          fireSteps(Infinity);
          enter(index + 1, { carry: sceneT - s.duration_s, age: dt });
        } else {
          if (!endAnnounced) {
            endAnnounced = true;
            fireSteps(Infinity);
            emit(index >= last && !single ? "end" : "hold");
            notify();
          }
          break;
        }
      }
      fireSteps(sceneT);
      setTracks(scenes[index], sceneT, false);
      putCamera(cameraAt(sceneT), dt);
    }

    // The picture is copied while a dissolve is near: before the next scene of the running flight, during
    // the wait on a start frame, and for one frame before a jump.
    const s = index >= 0 ? scenes[index] : null;
    const nextDissolves = phase === "run" && auto && !single && !!s && index < last && veiled(scenes[index + 1].in) && s.duration_s - sceneT <= ARM_S;
    const leadDissolves = !!pending && veiled(scenes[pending.index].in);
    const arm = !!later || nextDissolves || leadDissolves;
    let veil = 0;
    if (veilS > 0 && haveCopy && s) {
      if (sceneT >= veilS) veilS = 0;
      else veil = 1 - smooth(clamp01(sceneT / veilS));
    } else veilS = 0;
    if (!arm && veilS === 0) haveCopy = false;

    for (const fn of frameListeners) fn();
    const wipe = veilWipe && veil > 0;
    return { veil, push: wipe ? 1 : 1 + PUSH * (1 - veil), arm, wipe };
  }

  const find = (id: string | number) => (typeof id === "number" ? (id >= 0 && id <= last ? id : -1) : scenes.findIndex((s) => s.id === id));
  const state = () => ({
    phase,
    auto,
    single,
    holding: holding(),
    index,
    scene: index >= 0 ? scenes[index].id : null,
    scene_t: sceneT,
    total_t: index >= 0 ? scenes[index].offset + Math.min(sceneT, scenes[index].duration_s) : 0,
  });

  /** The same names as `twin.shared.tour` of the deck.gl twin, for the console, recorders and tests. */
  const api = {
    scenes,
    total_s: total,
    rate,
    log,
    play: () => (phase === "run" && !holding() ? undefined : toggle()),
    pause: () => pause(),
    toggle,
    next,
    prev,
    restart,
    go: (id: string | number) => (find(id) >= 0 ? go(find(id)) : undefined),
    start: (id: string | number = 0, opts?: { only?: boolean; lead_s?: number; own?: boolean; from_s?: number }) => (find(id) >= 0 ? start(find(id), opts) : undefined),
    showEnd: (id: string | number) => (find(id) >= 0 ? showEnd(find(id)) : undefined),
    state,
  };

  return {
    ...api,
    api,
    chapters: file.chapters ?? [],
    problems,
    find,
    chapterStep,
    frame,
    /** The page has copied the picture of the frame just drawn. */
    copied() {
      haveCopy = true;
    },
    /** For useSyncExternalStore. */
    get: () => snapshot,
    subscribe(fn: () => void) {
      listeners.add(fn);
      return () => {
        listeners.delete(fn);
      };
    },
    /** Called after every frame of the flight, for what moves (the time, the bar). */
    onFrame(fn: () => void) {
      frameListeners.add(fn);
      return () => {
        frameListeners.delete(fn);
      };
    },
  };
}

export type TourEngine = ReturnType<typeof createTour>;
export { clock };
