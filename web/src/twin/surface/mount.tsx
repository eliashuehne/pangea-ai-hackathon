// The surface "one bar" over this scene: one bar at the bottom, one statement at the top.
// Twin.tsx renders this component over the canvas (marked SURFACE there, see ../core/surface.ts).
//
// The surface itself is plain HTML and CSS (index.js). This component mounts it, builds its host from
// the store of the twin and from the props of the scene (host.ts), and tells it when something changed.
// The tools of the app that need more room (data overview, viewer settings, planner) open from the menu
// of the bar and are closed at the start. README.md in this folder says what the surface shows and what
// a layer can hand to it.

import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { getCityMeta, getOrtho, type CityMeta, type CityOrtho } from "../api";
import { twin, type Card } from "../core/store";
import type { SurfaceMountProps } from "../core/surface";
import { view as mapView } from "../core/view";
import { MODEL, MODEL_PLAN } from "../look";
import { setPlanner, usePlanner } from "../planner/store";
import { SidePanel } from "../SidePanel";
import { ViewOptions } from "../ViewOptions";
import { twinHost } from "./host";
import { createSurface, type Surface } from "./index.js";
import { keys } from "./keys";
import { withLead } from "./leads.js";
import { CityChatPanel } from "./CityChatPanel";
import { ProposalPanel } from "./ProposalPanel";
import { SmartPlannerPopover } from "./SmartPlannerPopover";
import { connect, ui } from "./ui";
import { usePlanMode } from "./usePlanMode";
import { closeProposalFlight, currentProposalFlight } from "../tour/proposal";
import { tourOf } from "../tour/tours";
import { useSelectedProposalFlight } from "./useProposalFlight";
import { useSaveCity } from "./useSaveCity";
import "./surface.css";

// The plan colour of the look that shows: the statement and the switch "Plan" take it.
const PLAN_COLOR = MODEL ? MODEL_PLAN.district : "#1aa89a";

export default function SurfaceMount(props: SurfaceMountProps) {
  const root = useRef<HTMLDivElement>(null);
  const surface = useRef<Surface | null>(null);
  const navigate = useNavigate();

  // The aerial photos (is there one, and its attribution) and the parts of the city (counts and call ids).
  const [ortho, setOrtho] = useState<CityOrtho | null>(null);
  const [meta, setMeta] = useState<CityMeta | null>(null);
  useEffect(() => {
    const ctl = new AbortController();
    setOrtho(null);
    setMeta(null);
    getOrtho(props.project, ctl.signal).then(setOrtho, () => undefined);
    getCityMeta(props.project, ctl.signal).then(setMeta, () => undefined);
    return () => ctl.abort();
  }, [props.project]);

  // The tools of the app. The planner brings its own toolbar and panel: while it is on, the bar and the
  // statement step away and the surface keeps one way back. The viewer settings open as a side panel.
  const plannerOn = usePlanner((s) => s.on);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [proposalsOpen, setProposalsOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const restoreCityPlan = useRef<(() => void) | null>(null);
  const saveCity = useSaveCity(props, plannerOn);
  const recording = ["shot", "scene", "tour", "autoplay", "film"].some((k) =>
    new URLSearchParams(window.location.search).has(k),
  );
  const planMode = usePlanMode(props.project, recording);

  const authored = tourOf(props.project);
  const proposalFlight = useSelectedProposalFlight(props, meta, planMode, !recording && !plannerOn);

  // What the host reads. It always sees the latest render, so it never holds stale state.
  const latest = useRef({ props, ortho, meta, plannerOn, navigate, saveCity, planMode, proposalFlight, authored });
  latest.current = { props, ortho, meta, plannerOn, navigate, saveCity, planMode, proposalFlight, authored };

  // Mount once per project.
  useEffect(() => {
    const node = root.current;
    if (!node) return;
    node.style.setProperty("--o2-plan", PLAN_COLOR);
    if (new URLSearchParams(window.location.search).get("cap") === "film") node.dataset.cap = "film"; // the caption without a box
    const host = twinHost({
      props: () => latest.current.props,
      ortho: () => latest.current.ortho,
      meta: () => latest.current.meta,
      open: (href) => latest.current.navigate(href),
      saveCity: () => latest.current.saveCity,
      tools: () => [
        { id: "proposals", label: "Proposals" },
        { id: "planner", label: "Planner", on: latest.current.plannerOn },
        { id: "settings", label: "Viewer settings" },
        { id: "data", label: "Data overview" },
        { id: "project", label: "Project details" },
      ],
      staticFlight: () => props.project === "valencia" && !!latest.current.authored && !recording,
      startCityFlight() {
        const { authored, planMode, proposalFlight, saveCity } = latest.current;
        if (!authored) return false;
        proposalFlight.cancel();
        closeProposalFlight(props.project);
        if (saveCity.active) saveCity.close();
        restoreCityPlan.current?.();
        const archived = planMode.proposals.find((proposal) => proposal.kind === "v0e");
        if (props.project === "valencia" && archived) {
          const selected = twin.get().proposal;
          twin.setProposal(archived.ref);
          const off = authored.subscribe(() => {
            if (authored.get().holding && authored.get().index === authored.scenes.length - 1) restoreCityPlan.current?.();
          });
          restoreCityPlan.current = () => {
            restoreCityPlan.current = null;
            off();
            if (twin.get().proposal === archived.ref) twin.setProposal(selected);
          };
        }
        authored.start(0, { own: true });
        return true;
      },
      openTool(id) {
        if (id === "proposals") setProposalsOpen(true);
        else if (id === "chat") setChatOpen(true);
        else if (id === "planner") setPlanner({ on: !latest.current.plannerOn });
        else if (id === "settings") setSettingsOpen(true);
        else if (id === "data") latest.current.navigate(`/projects/${encodeURIComponent(props.project)}/data`);
        else if (id === "project") latest.current.navigate({ search: "?panel=data" });
      },
      plannerOn: () => latest.current.plannerOn,
      closePlanner: () => setPlanner({ on: false }),
      planAlgo: () => latest.current.planMode.algo,
      planBusy: () => latest.current.planMode.busy,
      setPlanAlgo: (algo) => {
        latest.current.proposalFlight.cancel();
        closeProposalFlight(props.project);
        latest.current.planMode.setAlgo(algo);
      },
      proposalFlight: () => latest.current.proposalFlight,
    });
    const s = createSurface(node, host);
    surface.current = s;
    connect(s);
    s.update();

    // The clicked object of a layer (twin.select) shows as the statement, with its sentence.
    let shown: Card | null = null;
    const followSelection = () => {
      const card = twin.get().selection;
      if (card === shown) return;
      shown = card;
      s.object(card ? withLead(card) : null);
    };
    const offSelection = twin.subscribe(followSelection);
    followSelection();

    // Per frame: how far each worst case has played, and the clock of the flight. The values are the
    // store's; this loop only draws them.
    let frame = requestAnimationFrame(function tick() {
      s.frame();
      frame = requestAnimationFrame(tick);
    });
    const onTour = () => s.update();
    window.addEventListener("twin:tour", onTour);

    const nextGround = () => {
      const grounds = host.grounds?.() ?? [];
      if (grounds.length < 2) return;
      const i = grounds.findIndex((g) => g.id === host.state().ground);
      host.setGround?.(grounds[(i + 1) % grounds.length].id);
    };
    const copyCamera = () => {
      const v = mapView.get();
      if (!v) return;
      const text = JSON.stringify({ longitude: +v.longitude.toFixed(5), latitude: +v.latitude.toFixed(5), zoom: +v.zoom.toFixed(2), pitch: +v.pitch.toFixed(1), bearing: +v.bearing.toFixed(1) });
      navigator.clipboard?.writeText(text).catch(() => undefined);
      s.toast(`Camera copied: ${text}`);
    };
    const offKeys = [
      keys.on("0", () => host.setAll(), "All worst cases on / off"),
      keys.on("p", () => host.setMode(host.state().mode === "plan" ? "today" : "plan"), "Today / plan"),
      keys.on("s", nextGround, "Next ground"),
      keys.on("h", () => ui.setHidden(), "Hide / show the bar and the statement"),
      keys.on("i", () => s.about(), "About the data"),
      keys.on("?", () => s.about(), ""),
      keys.on(
        "escape",
        () => {
          if (latest.current.plannerOn) return setPlanner({ on: false });
          if (currentProposalFlight(props.project)) {
            closeProposalFlight(props.project);
            return;
          }
          latest.current.proposalFlight.cancel();
          restoreCityPlan.current?.();
          s.closeTransient();
          twin.select(null);
        },
        "Close",
      ),
      keys.on("c", copyCamera, "Copy the camera as JSON (for scenes of the flight)"),
    ];

    return () => {
      for (const off of offKeys) off();
      window.removeEventListener("twin:tour", onTour);
      cancelAnimationFrame(frame);
      offSelection();
      restoreCityPlan.current?.();
      connect(null);
      s.destroy();
      surface.current = null;
    };
  }, [props.project]);

  // After every render the props of the scene, the loaded extras or the planner may have changed.
  useEffect(() => {
    surface.current?.update();
  });

  return (
    <>
      <div ref={root} />
      <SmartPlannerPopover
        open={planMode.popoverOpen}
        minimized={planMode.minimized}
        run={planMode.latestRun}
        proposals={planMode.proposals}
        activeRef={planMode.activeRef}
        onSelectProposal={(ref) => {
          proposalFlight.cancel();
          closeProposalFlight(props.project);
          planMode.chooseProposal(ref);
        }}
        onMinimize={planMode.setMinimized}
        onClose={() => planMode.setPopoverOpen(false)}
        onRetry={planMode.retry}
        onOpenCompare={() => {
          planMode.setPopoverOpen(false);
          setProposalsOpen(true);
        }}
      />
      <SidePanel open={settingsOpen} onOpenChange={setSettingsOpen} title="Viewer settings" titleId="surface-viewer-settings-title">
        <ViewOptions value={props.view} onChange={props.changeView} layout="compact" />
      </SidePanel>
      <ProposalPanel project={props.project} open={proposalsOpen} onOpenChange={setProposalsOpen} />
      <CityChatPanel
        key={props.project}
        project={props.project}
        cityName={props.cityName || props.project}
        grids={props.grids}
        open={chatOpen}
        onOpenChange={setChatOpen}
      />
    </>
  );
}
