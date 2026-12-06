import { skipToken, useQuery } from "@tanstack/react-query";
import { api, isGatewayError } from "./client";
import type { SaveCityRun, SaveCityScene } from "./saveCity";

// GET /api/v1/projects/{id}/utopia (backend/twin_api/utopia/): the most livable version of the city with
// a livability and a resilience score, today and with the draft, and the scenes of its flight.

export interface UtopiaPart {
  key: string;
  label: string;
  today: number;
  utopia: number;
  receipt_ids: string[];
}

export interface UtopiaScore {
  today: number | null;
  utopia: number | null;
  parts: UtopiaPart[];
}

export interface UtopiaTiming {
  duration_s?: number | null;
  in?: "move" | "cut" | "dissolve" | "wipe" | null;
  in_s?: number | null;
  reveal_s?: number | null;
}

export interface Utopia {
  project_id: string;
  revision: number | null;
  livability: UtopiaScore;
  resilience: UtopiaScore;
  outputs: Record<string, number | null>;
  scenes: SaveCityScene[];
  flight: Record<string, UtopiaTiming>;
  receipt_ids: string[];
  limitations: string[];
}

/** The server answers 202 with this while it computes the draft of a large city. */
export interface UtopiaPending {
  status: "computing";
  project_id: string;
}

export const utopiaReady = (data: Utopia | UtopiaPending | undefined): data is Utopia =>
  !!data && !("status" in data && data.status === "computing");

export function useUtopia(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["projects", id, "utopia"],
    queryFn: enabled ? ({ signal }) => api.getUtopia(id, signal) : skipToken,
    staleTime: Infinity,
    retry: 1,
    refetchInterval: ({ state }) => {
      if (isGatewayError(state.error)) return state.errorUpdateCount < 6 ? 10000 : false;
      return state.data && !utopiaReady(state.data) ? 2000 : false;
    },
  });
}

/** The utopia as a completed run, so the player and the layer of Save the city play it unchanged. */
export function utopiaRun(utopia: Utopia, revision: number): SaveCityRun {
  const commit = "0".repeat(64);
  return {
    id: `utopia-${utopia.project_id}-${revision}`,
    project_id: utopia.project_id,
    baseline_revision: revision,
    status: "completed",
    steps: [],
    manifest: { baseline_commit: commit, proposal_commit: commit, warnings: utopia.limitations, scenes: utopia.scenes },
    error: null,
  };
}
