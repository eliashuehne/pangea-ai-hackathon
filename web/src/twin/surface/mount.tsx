// The surface "one bar" over this scene: one bar at the bottom, one statement at the top.
// Twin.tsx renders this component over the canvas (marked SURFACE there, see ../core/surface.ts).
//
// The surface itself is plain HTML and CSS (index.js). This component mounts it, builds its host from
// the store of the twin and from the props of the scene (host.ts), and tells it when something changed.
// README.md in this folder says what the surface shows and what a layer can hand to it.

import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { getCityMeta, getOrtho, type CityMeta, type CityOrtho } from "../api";
import { twin, type Card } from "../core/store";
import type { SurfaceMountProps } from "../core/surface";
import { view as mapView } from "../core/view";
import { MODEL, MODEL_PLAN } from "../look";
import { usePlanner } from "../planner/store";
import { twinHost } from "./host";
import { createSurface, type Surface } from "./index.js";
import { keys } from "./keys";
import { withLead } from "./leads.js";
import { connect, ui } from "./ui";
import "./surface.css";

// The plan colour of the look that shows: the statement and the switch "Plan" take it.
const PLAN_COLOR = MODEL ? MODEL_PLAN.district : "#1aa89a";

export default function SurfaceMount(props: SurfaceMountProps) {
  const root = useRef<HTMLDivElement>(null);
  const surface = useRef<Surface | null>(null);
  const latest = useRef(props);
  latest.current = props;
  const navigate = useNavigate();
  const open = useRef(navigate);
  open.current = navigate;

  // The aerial photos (is there one, and its attribution) and the parts of the city (counts and call ids).
  const [ortho, setOrtho] = useState<CityOrtho | null>(null);
  const [meta, setMeta] = useState<CityMeta | null>(null);
  const extra = useRef({ ortho, meta });
  extra.current = { ortho, meta };
  useEffect(() => {
    const ctl = new AbortController();
    setOrtho(null);
    setMeta(null);
    getOrtho(props.project, ctl.signal).then(setOrtho, () => undefined);
    getCityMeta(props.project, ctl.signal).then(setMeta, () => undefined);
    return () => ctl.abort();
  }, [props.project]);

  // Mount once per project. The host reads the latest props, so it never holds stale state.
  useEffect(() => {
    const node = root.current;
    if (!node) return;
    node.style.setProperty("--o2-plan", PLAN_COLOR);
    // Twin.tsx keeps the planner switch and the viewer settings at the top right and the camera controls at
    // the bottom right. The bar and the statement leave that room free (widths in px, with a gap of 16).
    node.classList.add("has-side");
    node.style.setProperty("--o2-side-top", "456px");
    node.style.setProperty("--o2-side-bottom", "396px");
    if (new URLSearchParams(window.location.search).get("cap") === "film") node.dataset.cap = "film"; // the caption without a box
    const host = twinHost({
      props: () => latest.current,
      ortho: () => extra.current.ortho,
      meta: () => extra.current.meta,
      open: (href) => open.current(href),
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
      keys.on("0", () => twin.allWorstCases(), "All worst cases on / off"),
      keys.on("p", () => twin.set({ mode: twin.get().mode === "plan" ? "today" : "plan" }), "Today / plan"),
      keys.on("s", nextGround, "Next ground"),
      keys.on("h", () => ui.setHidden(), "Hide / show the bar and the statement"),
      keys.on("i", () => s.about(), "About the data"),
      keys.on("?", () => s.about(), ""),
      keys.on(
        "escape",
        () => {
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
      connect(null);
      s.destroy();
      surface.current = null;
    };
  }, [props.project]);

  // The planner brings its own toolbar and panel. While it is on, the bar and the statement step away.
  const plannerOn = usePlanner((s) => s.on);
  useEffect(() => {
    root.current?.classList.toggle("is-away", plannerOn);
  }, [plannerOn]);

  // After every render the props of the scene or the loaded extras may have changed.
  useEffect(() => {
    surface.current?.update();
  });

  return <div ref={root} />;
}
