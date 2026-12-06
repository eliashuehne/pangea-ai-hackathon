import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useProject } from "@/app/api/hooks";
import { activeRun, useSaveCityReadiness, useSaveCityRun, useStartSaveCityRun } from "@/app/api/saveCity";
import { useUtopia, utopiaReady, utopiaRun } from "@/app/api/utopia";
import { projectTwinPath } from "@/app/routes/project/saveCityPresentation";
import { twin } from "../core/store";
import type { SurfaceMountProps } from "../core/surface";
import { clearChanges, currentChanges, openChanges, playableScenes, sceneEvidence, useCityChanges } from "../tour/saveCity";

const PROGRESS: Record<string, string> = {
  "check-data": "Checking city data",
  "compare-drafts": "Comparing housing, roads and parks together",
  housing: "Checking which districts can receive residents",
  roads: "Testing which crossings stay connected in a flood",
  transmission: "Checking where floodwater reaches power lines",
  parks: "Checking where residents can walk to a park",
  buildings: "Checking which buildings are exposed",
  active_travel: "Checking walking and cycling connections",
  transit: "Checking access to public transport",
  clean_power: "Checking where clean power can go",
  heat: "Checking walking routes for heat exposure",
  wetlands: "Checking where land can hold floodwater",
  shelters: "Checking which shelters residents can reach",
  services: "Checking access to critical services",
  habitat: "Checking land for habitat restoration",
  stress_test: "Testing the changes under the supported worst cases",
};

export function useSaveCity(props: SurfaceMountProps, plannerOn: boolean) {
  const { project, grids } = props;
  const detail = useProject(project);
  const revision = detail.data?.revision;
  const search = useLocation().search;
  const navigate = useNavigate();
  const params = useMemo(() => new URLSearchParams(search), [search]);
  const fromUrl = params.get("changes");
  const pinned = params.get("save_city_baseline");
  const recording = ["shot", "scene", "tour", "autoplay", "film"].some((key) => params.has(key));
  const readiness = useSaveCityReadiness(project, recording ? null : revision);
  const runId = params.get("save_city_run");
  const latest = useSaveCityRun(project, revision != null && !recording, runId);
  const start = useStartSaveCityRun(project);
  const changes = useCityChanges(project);
  const run = latest.data;
  const scenes = useMemo(() => playableScenes(run), [run]);
  const handledLink = useRef<string | null>(null);
  const initiated = useRef<string | null>(null);
  const navigation = useRef({ at: 0, left: false });
  const boundary = detail.data?.place?.bbox;
  const baseline = pinned && /^\d+$/.test(pinned) ? Number(pinned) : revision;
  // The utopia draft (GET /utopia): asked for by ?utopia=1 or by the menu, played by the same player.
  const [utopiaAsked, setUtopiaAsked] = useState(() => params.get("utopia") === "1");
  const utopia = useUtopia(project, utopiaAsked && revision != null && !recording);
  const openedUtopia = useRef<string | null>(null);

  useEffect(() => {
    const mark = () => { navigation.current.at = performance.now(); };
    const markMap = (event: Event) => {
      if (event.target instanceof Element && event.target.closest("canvas")) mark();
    };
    const markKey = (event: KeyboardEvent) => {
      if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "q", "e"].includes(event.key)) mark();
    };
    const markHidden = () => {
      if (document.hidden) navigation.current.left = true;
    };
    window.addEventListener("pointerdown", markMap);
    window.addEventListener("wheel", markMap, { passive: true });
    window.addEventListener("keydown", markKey);
    document.addEventListener("visibilitychange", markHidden);
    return () => {
      clearChanges(project);
      window.removeEventListener("pointerdown", markMap);
      window.removeEventListener("wheel", markMap);
      window.removeEventListener("keydown", markKey);
      document.removeEventListener("visibilitychange", markHidden);
    };
  }, [project]);

  useEffect(() => {
    if (!fromUrl || !run?.manifest || !scenes.length || !grids || recording || run.baseline_revision !== baseline) return;
    const identity = `${run.id}:${fromUrl}`;
    if (handledLink.current === identity) return;
    handledLink.current = identity;
    openChanges(run, boundary, grids, fromUrl === "play" ? undefined : fromUrl);
  }, [baseline, boundary, fromUrl, grids, recording, run, scenes.length]);

  useEffect(() => {
    if (run?.id !== initiated.current || run?.status !== "completed" || !grids || !scenes.length) return;
    initiated.current = null;
    if (run.baseline_revision !== baseline || plannerOn || navigation.current.left || document.hidden
      || performance.now() - navigation.current.at < 6000 || document.body.dataset.ready !== "1") return;
    openChanges(run, boundary, grids);
  }, [baseline, boundary, grids, plannerOn, run, scenes.length]);

  useEffect(() => {
    const data = utopia.data;
    if (!utopiaAsked || !utopiaReady(data) || !grids || revision == null || recording || !data.scenes.length) return;
    const identity = `${project}:${revision}`;
    if (openedUtopia.current === identity) return;
    const open = () => {
      openedUtopia.current = identity;
      openChanges(utopiaRun(data, revision), boundary, grids, undefined, data.flight);
    };
    if (document.body.dataset.ready === "1") return open();
    const wait = window.setInterval(() => {
      if (document.body.dataset.ready !== "1") return;
      window.clearInterval(wait);
      open();
    }, 250);
    return () => window.clearInterval(wait);
  }, [boundary, grids, project, recording, revision, utopia.data, utopiaAsked]);

  const play = (scene?: string) => {
    if (!run || !grids || !scenes.length) return;
    if (run.baseline_revision !== baseline) {
      const next = new URLSearchParams({ changes: scene ?? "play", save_city_baseline: String(run.baseline_revision), save_city_run: run.id });
      void navigate(`${projectTwinPath(project)}?${next}`);
      return;
    }
    openChanges(run, boundary, grids, scene);
  };
  const close = () => {
    clearChanges(project);
    if (!params.has("save_city_baseline") && !params.has("changes")) return;
    const next = new URLSearchParams(params);
    next.delete("save_city_baseline");
    next.delete("changes");
    next.delete("save_city_run");
    void navigate({ search: next.toString() }, { replace: true });
  };
  const startRun = () => {
    if (activeRun(run) || start.isPending || baseline !== revision) return;
    navigation.current = { at: -Infinity, left: document.hidden };
    start.mutate(undefined, { onSuccess: (started) => { initiated.current = started.id; } });
  };
  const running = activeRun(run);
  const runStep = run?.steps.find((step) => step.status === "running");
  const finished = run?.steps.filter((step) => !["queued", "running"].includes(step.status)).length ?? 0;
  const total = run?.steps.length ?? 0;
  const stepCount = runStep && total > 1 ? `Step ${Math.min(finished + 1, total)} of ${total}: ` : "";
  const mutationError = start.error?.message;
  const utopiaText = utopiaAsked && !openedUtopia.current
    ? (utopia.error ? `The utopia draft failed: ${utopia.error.message}`
      : utopia.isFetching || (utopia.data && !utopiaReady(utopia.data)) ? "Drawing the utopia draft of the city" : null)
    : null;
  const viewingRun = !!run && (run.id === start.data?.id || run.id === runId || !!fromUrl);
  const text = mutationError ?? utopiaText
    ?? (start.isPending ? "Starting Save the city"
      : !viewingRun ? null
      : running ? (runStep ? stepCount + (PROGRESS[runStep.key] ?? runStep.label) : run?.status === "queued" ? "Waiting for the worker to start the run" : "Checking city data")
      : run?.status === "failed" ? run.error ?? "The proposal run failed."
      : scenes.length && !changes ? "Your city proposal is ready."
      : run?.status === "completed" && !scenes.length ? "This run finished without a playable proposal."
      : null);
  const canStart = !recording && !!readiness.data && readiness.data.revision === revision && baseline === revision
    && readiness.data.can_start !== false && latest.isSuccess
    && !start.isPending && !running && (run?.status !== "completed" || run.baseline_revision !== revision || run.can_recompare === true);
  return {
    canStart: canStart && !runId,
    retry: run?.status === "failed" || !!mutationError,
    text,
    canPlay: !recording && !!grids && scenes.length > 0,
    canUtopia: !recording && !!grids && revision != null,
    utopia: () => {
      openedUtopia.current = null;
      if (!utopiaAsked) setUtopiaAsked(true);
      else if (utopiaReady(utopia.data) && grids && revision != null) {
        openedUtopia.current = `${project}:${revision}`;
        openChanges(utopiaRun(utopia.data, revision), boundary, grids, undefined, utopia.data.flight);
      }
    },
    active: !!changes,
    warnings: run?.manifest?.warnings ?? [],
    scenes: scenes.filter((scene) => scene.mode !== "today").map(({ id, title }) => ({ id, title })),
    start: startRun,
    play,
    close,
    hasEvidence: () => {
      const current = currentChanges(project);
      return !!current?.scenes.some(({ id }) => id === current.tour.get().scene);
    },
    evidence() {
      const current = currentChanges(project);
      const scene = current?.scenes.find(({ id }) => id === current.tour.get().scene);
      if (scene) twin.select(sceneEvidence(scene, current?.reasons[scene.id]));
    },
  };
}
