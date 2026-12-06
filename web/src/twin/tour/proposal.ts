import { useSyncExternalStore } from "react";
import type { FlightStop, ProposalFlight } from "@/app/api/proposalFlight";
import { twin } from "../core/store";
import type { SurfaceMountProps } from "../core/surface";
import { view as mapView, type MapView } from "../core/view";
import type { MoveFlow } from "../layers/moves/model";
import { createTour, type SceneCamera, type TourScene } from "./engine";

export function moveFlow(stop: FlightStop): MoveFlow[] {
  return stop.destination ? [{
    from: stop.origin, to: stop.destination, radius_m: stop.radius_m ?? 25,
    marks: stop.marks ?? 2, hazard: stop.hazard ?? undefined,
  }] : [];
}

type Bounds = [number, number, number, number];

function frame([w, s, e, n]: Bounds, pitch: number, bearing = 0): MapView {
  const latitude = (s + n) / 2;
  const span = Math.max(e - w, (n - s) / Math.max(0.08, Math.cos(latitude * Math.PI / 180)), 0.0018);
  return { longitude: (w + e) / 2, latitude, zoom: Math.min(18, Math.max(1, Math.log2(360 * 430 / (512 * span)))), pitch, bearing };
}

function near([x, y]: [number, number]): Bounds {
  return [x - 0.0012, y - 0.0009, x + 0.0012, y + 0.0009];
}

function route(stop: FlightStop): Bounds {
  const [ax, ay] = stop.origin;
  const [bx, by] = stop.destination ?? stop.origin;
  return [Math.min(ax, bx) - 0.001, Math.min(ay, by) - 0.001, Math.max(ax, bx) + 0.001, Math.max(ay, by) + 0.001];
}

const CHANGE: Record<FlightStop["kind"], string> = {
  relocation: "Residents relocate from this area to the receiving district.",
  freed_land: "The plan clears buildings where it frees land.",
  crossing: "The plan adds or improves a crossing here.",
  park: "The plan adds green space here.",
  shelter: "The plan designates a shelter here.",
  shade: "The plan adds shade along this route.",
  power: "The plan strengthens a section of the power network here.",
};

const HAZARD = { river: "river flooding", coast: "coastal flooding", fire: "wildfire" };

export function compileProposalTour(
  flight: ProposalFlight, extent: Bounds, label: string, hazards: readonly string[], reducedMotion: boolean,
) {
  const [lead, second] = flight.stops;
  const wide = frame(extent, 39, -14);
  const overhead = frame(extent, 6);
  const close = frame(lead.bbox ?? near(lead.origin), 48, 16);
  const follow = frame(route(lead), 12);
  const hazard = lead.hazard && hazards.includes(lead.hazard) ? lead.hazard : null;
  const riskCaption = hazard ? `The city’s model shows ${HAZARD[hazard]} around this site.` : "This is the site before the proposed change.";
  const hazardSwitch = hazard ? { [hazard]: true } : {};
  const moves = moveFlow(lead);
  const plan = { mode: "plan", all: false } as const;
  const comparison = frame(second?.bbox ?? (second ? near(second.origin) : route(lead)), second ? 41 : 16, 12);
  const secondMoves = second ? moveFlow(second) : [];
  const aftermath = moves.length ? "Follow the route to the district receiving residents. Roofs there change as the moves arrive."
    : "Pull back to see where the intervention sits in the surrounding city.";
  const formatter = new Intl.NumberFormat();
  const outcome = flight.outcome;
  const summary = outcome
    ? `Modeled residents exposed to the assessed hazards: ${formatter.format(outcome.today)} today → ${formatter.format(outcome.plan)} in the plan.`
    : "This view shows the proposed changes across the city. A verified citywide exposure comparison is unavailable.";
  const scenes: TourScene[] = [
    { id: "establish", title: "City today", duration_s: 20, view: wide,
      end: { ...wide, zoom: wide.zoom + 0.35 }, set: { mode: "today", all: false, on: { moves: false } },
      caption: {
        place: "Start above the city and follow the camera to the neighborhood where the plan first changes the map.",
        change: "Start above the city before any changes. The first stop shows what the plan is responding to.",
        outcome: "Start with the city as it stands today. At the end, we’ll compare what the model projects under the plan.",
      }[flight.emphasis] },
    { id: "risk", title: "What’s at risk", duration_s: 30, view: close,
      set: { mode: "today", all: false, on: hazardSwitch }, caption: riskCaption },
    { id: "reveal", title: "What changes", duration_s: 35, view: close,
      set: { mode: "today", all: false, on: hazardSwitch },
      caption: "Watch the same site as the plan comes into view.",
      steps: [{ at_s: 4, set: { mode: "plan" }, caption: CHANGE[lead.kind] },
        ...(moves.length ? [{ at_s: 16, caption: "Buildings on land the plan clears sink as the new land use appears." }] : [])] },
    { id: "follow", title: "Where it leads", duration_s: 35, view: moves.length ? follow : frame(route(lead), 27),
      end: lead.destination ? { ...frame(near(lead.destination), 39, 12) } : undefined,
      set: { ...plan, on: { moves: !!moves.length } }, moves, caption: aftermath },
    { id: "context", title: second ? "Another change" : "The wider view", duration_s: 35, view: second ? comparison : overhead,
      set: { ...plan, mode: second ? "today" : "plan", on: { moves: false } },
      moves: secondMoves,
      caption: second ? "Here is a second site as it looks today." : "From above, the plan shows where changes are concentrated.",
      steps: second ? [{ at_s: 8, set: { mode: "plan", on: { moves: !!secondMoves.length } }, caption: CHANGE[second.kind] }] : [] },
    { id: "outcome", title: `${label} outcome`, duration_s: 25, view: overhead, set: { ...plan, on: { moves: false } },
      caption: summary, sub: outcome?.limitation ?? undefined },
  ];
  const shots: Record<string, SceneCamera> = {
    risk: { in: "cut" },
    reveal: { in: "cut", tracks: { plan: [[0, 0], [4, 0], [12, 1]] } },
    follow: { in: "dissolve", in_s: 1.4, tracks: { moves: [[0, 0], [4, 0], [25, moves.length ? 1 : 0]] } },
    context: { in: "dissolve", in_s: 1.4, ...(second ? { tracks: {
      plan: [[0, 0], [8, 0], [16, 1]], moves: [[0, 0], [14, 0], [29, secondMoves.length ? 1 : 0]],
    } } : {}) },
    outcome: { in: "dissolve", in_s: 1.4 },
  };
  if (reducedMotion) {
    for (const scene of scenes) {
      delete scene.end;
      shots[scene.id] = { ...shots[scene.id], in: "cut" };
    }
  }
  return createTour({ rate: 1, target_s: 180, scenes }, { default: { in: "move", in_s: 6 }, scenes: shots });
}

interface Playback {
  project: string;
  label: string;
  flight: ProposalFlight;
  tour: ReturnType<typeof compileProposalTour>;
  restore: () => void;
}

let active: Playback | null = null;
const listeners = new Set<() => void>();

export const currentProposalFlight = (project: string) => active?.project === project ? active : null;
export function subscribeProposalFlight(fn: () => void) {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}
export function useProposalFlight(project: string) {
  return useSyncExternalStore(subscribeProposalFlight, () => currentProposalFlight(project));
}

export function startProposalFlight(props: SurfaceMountProps, flight: ProposalFlight, extent: Bounds, label: string, hazards: string[]) {
  closeProposalFlight(props.project);
  const saved = { ...twin.get() };
  const camera = mapView.get();
  const progress = { ...saved.progress };
  const plan = saved.plan;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const tour = compileProposalTour(flight, extent, label, hazards, reduced);
  active = { project: props.project, label, flight, tour, restore() {
    twin.setProposal(saved.proposal);
    twin.set({ mode: saved.mode, on: saved.on, progress, plan }, { instant: true });
    twin.select(saved.selection);
    props.changeView(props.view);
    props.setGroundMode(props.groundMode);
    if (camera) mapView.set(camera);
  } };
  twin.select(null);
  twin.setProposal(flight.proposal_commit);
  twin.set({ mode: "today", plan: 0, on: Object.fromEntries(twin.controls().map(({ id }) => [id, false])) }, { instant: true });
  props.changeView({ ...props.view, model: "generated", time: "day" });
  props.setGroundMode("map");
  tour.start(0, { own: true, lead_s: 0 });
  for (const fn of listeners) fn();
}

export function closeProposalFlight(project: string, restore = true) {
  if (!active || active.project !== project) return false;
  const previous = active;
  active = null;
  previous.tour.pause();
  if (restore) previous.restore();
  else {
    if (twin.get().proposal === previous.flight.proposal_commit) twin.setProposal(null);
    mapView.release();
  }
  for (const fn of listeners) fn();
  return true;
}
