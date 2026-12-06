// The moves of residents as circles and dots (motion study, direction U1): where the circles, the line and
// the travelling marks of each move are for a position P of the clock. No three.js, no React.
//
// The clock P runs from 0 to 1. In its first part the circles appear at the origins; then the moves are told
// one after the other: the line grows from the origin to the destination, the marks leave, the circle at the
// origin shrinks, the marks arrive, the circle at the destination grows.

/** One move as a scene of the flight tells it (`moves` in a scene list). */
export interface MoveFlow {
  /** Origin and destination: [longitude, latitude]. */
  from: [number, number];
  to: [number, number];
  /** A point the path bends towards. Without it the path bends 14 percent of its length to the right. */
  ctrl?: [number, number];
  /** Radius of the circles in metres. The study draws 2.1 m times the square root of the residents. */
  radius_m: number;
  /** How many marks travel. The study draws one per 400 residents, at least 2 and at most 12. */
  marks: number;
  /** The worst case the origin lies in: its hue colours the origin. Default "river". */
  hazard?: "river" | "coast" | "fire";
  /** The stretch of the clock this move takes, [start, end] from 0 to 1. Default: the moves share the clock evenly. */
  clock?: [number, number];
}

const ORIGINS = 0.1; // share of the clock in which the circles at the origins appear
const END = 0.95; // the last move has arrived at this share
// Within the stretch of one move, as shares of that stretch (the values of the study's short cut):
const LINE_FROM = 0.06;
const LINE_TO = 0.36;
const LEAVE_FROM = 0.26;
const LEAVE_TO = 0.6;
const TRAVEL = 0.32;
const BEND = 0.14;

const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
const smooth = (t: number) => t * t * (3 - 2 * t);
const easeOut = (t: number) => 1 - Math.pow(1 - clamp01(t), 3);

export interface Flow extends MoveFlow {
  ctrl: [number, number];
  lineFrom: number;
  lineTo: number;
  leaveFrom: number;
  leaveTo: number;
  travel: number;
  /** When each mark leaves. */
  leaves: number[];
}

export interface FlowState {
  /** Radius of the ring that stays at the origin, so the origin can be read after everyone has left. */
  outline_m: number;
  /** Radius of the circle at the origin: the residents who still live there. */
  origin_m: number;
  /** Radius of the circle at the destination: the residents who have arrived. */
  landing_m: number;
  /** How far the line has grown, 0 to 1. */
  line: number;
  head: boolean;
  marks: { on: boolean; at: [number, number]; mix: number }[];
}

/** mPerLon, mPerLat: metres per degree at the city, for the bend of a path without `ctrl`. */
export function createMoves(list: MoveFlow[], mPerLon: number, mPerLat: number) {
  const n = Math.max(1, list.length);
  const stretch = (END - ORIGINS) / n;
  const flows: Flow[] = list.map((f, i) => {
    const own = f.clock && f.clock[1] > f.clock[0] ? f.clock : null;
    const t0 = own ? own[0] : ORIGINS + i * stretch;
    const span = own ? own[1] - own[0] : stretch;
    let ctrl = f.ctrl;
    if (!ctrl) {
      const dx = (f.to[0] - f.from[0]) * mPerLon;
      const dy = (f.to[1] - f.from[1]) * mPerLat;
      ctrl = [(f.from[0] + f.to[0]) / 2 + (dy * BEND) / mPerLon, (f.from[1] + f.to[1]) / 2 - (dx * BEND) / mPerLat];
    }
    const leaveFrom = t0 + LEAVE_FROM * span;
    const leaveTo = t0 + LEAVE_TO * span;
    const count = Math.max(1, Math.round(f.marks));
    return {
      ...f,
      ctrl,
      lineFrom: t0 + LINE_FROM * span,
      lineTo: t0 + LINE_TO * span,
      leaveFrom,
      leaveTo,
      travel: TRAVEL * span,
      leaves: Array.from({ length: count }, (_, k) => (count === 1 ? leaveFrom : leaveFrom + ((leaveTo - leaveFrom) * k) / (count - 1))),
    };
  });

  /** A point on the path of a move, e from 0 (origin) to 1 (destination): [longitude, latitude]. */
  const flowPoint = (f: Flow, e: number): [number, number] => {
    const a = (1 - e) * (1 - e);
    const b = 2 * (1 - e) * e;
    const c = e * e;
    return [a * f.from[0] + b * f.ctrl[0] + c * f.to[0], a * f.from[1] + b * f.ctrl[1] + c * f.to[1]];
  };

  /** A point `along` metres ahead and `side` metres to the left of the direction of travel at the destination. */
  const atLanding = (f: Flow, along: number, side: number): [number, number] => {
    const a = flowPoint(f, 0.94);
    const dx = (f.to[0] - a[0]) * mPerLon;
    const dy = (f.to[1] - a[1]) * mPerLat;
    const len = Math.hypot(dx, dy) || 1;
    return [f.to[0] + ((dx / len) * along - (dy / len) * side) / mPerLon, f.to[1] + ((dy / len) * along + (dx / len) * side) / mPerLat];
  };

  /** Circles, line and marks of every move at the position P of the clock. */
  function stateAt(P: number): FlowState[] {
    const shown = easeOut(P / ORIGINS);
    return flows.map((f) => {
      const left = clamp01((P - f.leaveFrom) / (f.leaveTo - f.leaveFrom));
      return {
        outline_m: f.radius_m * shown,
        origin_m: f.radius_m * shown * Math.sqrt(1 - left),
        landing_m: f.radius_m * Math.sqrt(clamp01((P - (f.leaveFrom + f.travel)) / (f.leaveTo - f.leaveFrom))),
        line: clamp01((P - f.lineFrom) / (f.lineTo - f.lineFrom)),
        head: P >= f.lineTo,
        marks: f.leaves.map((leave) => {
          const u = clamp01((P - leave) / f.travel);
          const e = smooth(u);
          return { on: u > 0 && u < 1, at: flowPoint(f, e), mix: e };
        }),
      };
    });
  }

  return { flows, mPerLon, mPerLat, flowPoint, atLanding, stateAt };
}

export type Moves = ReturnType<typeof createMoves>;
