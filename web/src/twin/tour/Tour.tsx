// The flight inside the canvas: gives the engine the frame's dt, shows its dissolves, takes the keys and the
// start state from the URL, and publishes the flight on window.twin.shared.tour.
// The engine (engine.ts) sets the camera through core/view.ts; the camera rig of the scene applies it.

import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useRef } from "react";
import { shared } from "../core/expose";
import { LEAD_S, type TourEngine } from "./engine";

// ?scene=<id>          the scene in its end state
// ?scene=<id>&play=1   plays this one scene, starting from the end of the scene before it
// ?shot=<n>            plays the shot <n> of the list "film" (its scene "shot<n>") alone
// ?autoplay=1          the whole list
// ?lead=<seconds>      wait on the start frame before playing (default LEAD_S)
// ?from=<seconds>      with ?shot: start this far into the shot, with everything as it stands at that time
function wantedStart(tour: TourEngine) {
  const q = new URLSearchParams(window.location.search);
  const shot = q.get("shot");
  const wanted = shot != null ? (tour.find(`shot${shot}`) >= 0 ? `shot${shot}` : shot) : q.get("scene");
  const autoplay = q.get("autoplay") === "1";
  if (!wanted && !autoplay) return null;
  const index = wanted ? tour.find(wanted) : 0;
  if (index < 0) {
    console.warn(`[twin] flight: no scene "${wanted}"`);
    return null;
  }
  const lead_s = q.has("lead") ? Math.max(0, Number(q.get("lead")) || 0) : LEAD_S;
  const from_s = shot != null ? Math.max(0, Number(q.get("from")) || 0) : 0;
  return { index, play: !wanted || shot != null || q.get("play") === "1", only: !!wanted, own: shot != null, lead_s, from_s };
}

const INTERACTIVE = 'input, textarea, select, button, a, [contenteditable="true"], [role="switch"], [role="radio"], [role="menuitem"]';

export function Tour({ tour, fromUrl = true }: { tour: TourEngine; fromUrl?: boolean }) {
  const gl = useThree((s) => s.gl);
  const copy = useRef<HTMLCanvasElement | null>(null);
  const wipeEdge = useRef<HTMLDivElement | null>(null);
  const arm = useRef(false);
  const begun = useRef(false);

  useEffect(() => {
    if (!tour) return;
    shared.tour = tour.api;
    // A scene opened in its end state is set at once, so the first picture is already that scene.
    const wanted = fromUrl ? wantedStart(tour) : null;
    if (wanted && !wanted.play) {
      begun.current = true;
      tour.showEnd(wanted.index);
    }
    const onKey = (e: KeyboardEvent) => {
      // Shift with an arrow turns the camera (camera rig), so the flight takes the keys only without modifiers.
      if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || e.defaultPrevented) return;
      const el = e.target instanceof Element ? e.target : null;
      if (el?.closest(INTERACTIVE)) return;
      const act = (
        {
          " ": tour.toggle,
          ArrowRight: tour.next,
          ArrowLeft: tour.prev,
          r: tour.restart,
          PageDown: () => tour.chapterStep(1),
          PageUp: () => tour.chapterStep(-1),
        } as Record<string, () => void>
      )[e.key.length === 1 ? e.key.toLowerCase() : e.key];
      if (!act) return;
      e.preventDefault();
      act();
    };
    window.addEventListener("keydown", onKey);
    // The copy of the picture that a dissolve fades out, laid over the canvas.
    const canvas = document.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    Object.assign(canvas.style, { position: "absolute", inset: "0", width: "100%", height: "100%", pointerEvents: "none", visibility: "hidden", transformOrigin: "50% 50%" });
    gl.domElement.parentElement?.appendChild(canvas);
    // The edge of a wipe: a thin white line where the picture before ends.
    const edge = document.createElement("div");
    edge.setAttribute("aria-hidden", "true");
    Object.assign(edge.style, { position: "absolute", top: "0", bottom: "0", width: "2px", marginLeft: "-1px", background: "rgba(255,255,255,0.92)", boxShadow: "0 0 0 1px rgba(0,0,0,0.08)", pointerEvents: "none", visibility: "hidden" });
    gl.domElement.parentElement?.appendChild(edge);
    wipeEdge.current = edge;
    const signal = () => window.dispatchEvent(new Event("twin:tour"));
    const unsubscribe = fromUrl ? undefined : tour.subscribe(signal);
    signal();
    copy.current = canvas;
    return () => {
      window.removeEventListener("keydown", onKey);
      unsubscribe?.();
      canvas.remove();
      edge.remove();
      copy.current = null;
      wipeEdge.current = null;
      if (shared.tour === tour.api) delete shared.tour;
    };
  }, [tour, gl, fromUrl]);

  // Before the clock of the store and the camera rig (priority 0), so a scene's switches and its camera
  // take effect in the frame they are set.
  useFrame((_, dt) => {
    if (!tour) return;
    // ?autoplay=1 and ?scene=<id>&play=1 begin once the scene is built: the same signal recorders wait for.
    if (!begun.current && document.body.dataset.ready === "1") {
      begun.current = true;
      const wanted = fromUrl ? wantedStart(tour) : null;
      if (wanted) tour.start(wanted.index, { only: wanted.only, lead_s: wanted.lead_s, own: wanted.own, from_s: wanted.from_s });
    }
    const out = tour.frame(dt);
    arm.current = out.arm;
    const canvas = copy.current;
    if (!canvas) return;
    const edge = wipeEdge.current;
    if (out.veil > 0) {
      canvas.style.visibility = "visible";
      if (out.wipe) {
        // A wipe keeps the picture before whole and moves its left edge across the screen.
        const at = `${((1 - out.veil) * 100).toFixed(2)}%`;
        canvas.style.opacity = "1";
        canvas.style.transform = "none";
        canvas.style.clipPath = `inset(0 0 0 ${at})`;
        if (edge) {
          edge.style.left = at;
          edge.style.visibility = "visible";
        }
      } else {
        canvas.style.opacity = String(out.veil);
        canvas.style.transform = `scale(${out.push})`;
        canvas.style.clipPath = "none";
        if (edge) edge.style.visibility = "hidden";
      }
    } else {
      if (canvas.style.visibility !== "hidden") canvas.style.visibility = "hidden";
      if (edge && edge.style.visibility !== "hidden") edge.style.visibility = "hidden";
    }
  }, -1);

  // After the picture is drawn (the effect composer draws at priority 1): copy it while a dissolve is near.
  useFrame(() => {
    const canvas = copy.current;
    if (!tour || !canvas || !arm.current) return;
    const source = gl.domElement;
    if (canvas.width !== source.width || canvas.height !== source.height) {
      canvas.width = source.width;
      canvas.height = source.height;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(source, 0, 0);
    tour.copied();
  }, 2);

  return null;
}
