import type { FeatureCollection } from "@/twin/api";

type Point = [number, number];

export interface FlightStop {
  id: string;
  kind: "relocation" | "freed_land" | "crossing" | "park" | "shelter" | "shade" | "power";
  origin: Point;
  destination: Point | null;
  hazard: "river" | "coast" | "fire" | null;
  geometry: FeatureCollection["features"][number]["geometry"] | null;
  bbox: [number, number, number, number] | null;
  radius_m: number | null;
  marks: number | null;
}

export interface ProposalFlight {
  revision: number;
  baseline_commit: string;
  proposal_commit: string;
  story_status: "default" | "queued" | "running" | "ready" | "failed";
  story: "default" | "smart";
  emphasis: "place" | "change" | "outcome";
  stops: FlightStop[];
  moves: FlightStop[];
  outcome: { today: number; plan: number; receipt_ids: string[]; limitation: string | null } | null;
}
