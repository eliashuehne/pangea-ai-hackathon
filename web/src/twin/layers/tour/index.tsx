// The flight as a layer: the scene lists of ../../tour/projects/<project>/, played in this scene.
// Everything it is made of lives in web/src/twin/tour/ (README.md there). This file only mounts it inside
// the canvas and hands the sentence of the current scene to the surface (ui.caption, surface/ui.ts), which
// shows it as #caption above the bar. The flight has no switch and no panel: the surface shows the player
// from twin.shared.tour, and the keys work without it.
//
// ?follow=1 (the scene as an underlay of another page) has no flight: its camera comes from the parent.
// ?caption=0 keeps the captions away, for clean plates.

import { useEffect } from "react";
import { twin, useTwin } from "../../core/store";
import { ui } from "../../surface/ui";
import { resolveCaption, type CaptionPart } from "../../tour/captions";
import type { TourEngine } from "../../tour/engine";
import { Tour } from "../../tour/Tour";
import { useProposalFlight } from "../../tour/proposal";
import { ChangeGeometry } from "../save-city";
import { tourOf, useTourState } from "../../tour/tours";
import { useCityChanges } from "../../tour/saveCity";
import type { LayerContext, LayerDef } from "../types";

const query = () => new URLSearchParams(window.location.search);

const ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (text: string) => text.replace(/[&<>"']/g, (c) => ESCAPES[c]);
/** The parts of a caption as the surface draws them: a number bold, a missing receipt as a badge. */
const html = (parts: CaptionPart[]) =>
  parts.map((p) => (p.kind === "number" ? `<b>${esc(p.text)}</b>` : p.kind === "missing" ? `<span class="badge">${esc(p.text)}</span>` : esc(p.text))).join("");
/** A call id is shown as it is, a source address by its host. */
function receipt(r: string) {
  if (!/^https?:/.test(r)) return `receipt ${esc(r)}`;
  try {
    return `source ${esc(new URL(r).hostname)}`;
  } catch {
    return "source";
  }
}

/** Hands the sentence of the scene or of the step the flight is in to the surface. Draws nothing itself. */
function Sentence({ tour, numbers }: { tour: TourEngine; numbers: LayerContext["numbers"] }) {
  const shown = useTourState(tour).caption;
  // A layer that registers its switch later changes what a caption can say.
  const registered = useTwin((s) => Object.keys(s.on).length);
  useEffect(() => {
    const scene = shown ? tour.scenes[shown.scene] : null;
    // Without the register no number can be shown, so the caption waits until it is loaded.
    const caption = scene && numbers.size ? resolveCaption(scene, shown?.step == null ? null : scene.steps[shown.step], { numbers, controls: twin.controls() }) : null;
    if (!caption) return ui.caption("");
    // The flight is read in passing: the box shows the line alone. The receipts of its numbers sit in the
    // tooltip of the line, and every card and the data page show them in full.
    const small = html(caption.sub);
    const receipts = caption.receipts.map(receipt).join(" · ");
    const line = receipts ? `<span title="${receipts}">${html(caption.parts)}</span>` : html(caption.parts);
    ui.caption(line + (small ? `<small>${small}</small>` : ""));
  }, [tour, shown, numbers, registered]);
  useEffect(() => () => ui.caption(""), []);
  return null;
}

function GeneratedSentence({ tour }: { tour: TourEngine }) {
  const state = useTourState(tour);
  const scene = tour.scenes[state.index];
  useEffect(() => {
    const last = state.index === tour.scenes.length - 1;
    ui.caption(state.phase === "run" && (!state.holding || last) && scene?.caption ? esc(scene.caption) : "");
  }, [scene, state.phase, state.holding, state.index, tour]);
  useEffect(() => () => ui.caption(""), []);
  return null;
}

function ProposalSentence({ playback }: { playback: NonNullable<ReturnType<typeof useProposalFlight>> }) {
  const { tour, label, flight } = playback;
  const { caption: shown } = useTourState(tour);
  const mode = useTwin((state) => state.mode);
  useEffect(() => {
    if (!shown) return ui.caption("");
    const scene = tour.scenes[shown.scene];
    const part = shown.step == null ? scene : scene.steps[shown.step];
    const text = esc(part.caption ?? scene.caption ?? "");
    const outcome = scene.id === "outcome" ? flight.outcome : null;
    const limitation = part.sub ? `<small>${esc(part.sub)}</small>` : "";
    const evidence = outcome ? ' <button type="button" class="o2-num" data-proposal-evidence>Evidence</button>' : "";
    ui.caption(`<b>${esc(mode === "today" ? "Today" : label)}</b> · ${text}${evidence}${limitation}`);
  }, [shown, tour, label, mode, flight]);
  useEffect(() => () => ui.caption(""), []);
  return null;
}

function ProposalGeometry({ playback, project, meta, time }: Pick<LayerContext, "project" | "meta" | "time"> & {
  playback: NonNullable<ReturnType<typeof useProposalFlight>>;
}) {
  const state = useTourState(playback.tour);
  const mode = useTwin((s) => s.mode);
  const stop = state.scene === "context" ? playback.flight.stops[1]
    : state.scene === "reveal" || state.scene === "follow" ? playback.flight.stops[0] : undefined;
  if (mode !== "plan" || !stop?.bbox || !stop.geometry || stop.kind === "freed_land") return null;
  return <ChangeGeometry key={stop.id} project={project} meta={meta} time={time} focused scene={{
    id: stop.id, title: stop.kind, caption: "", bbox: stop.bbox, mode: "plan", receipt_ids: [],
    features: { type: "FeatureCollection", features: [{ type: "Feature", geometry: stop.geometry, properties: {} }] },
  }} />;
}

function Scene({ project, numbers, meta, time }: LayerContext) {
  const changes = useCityChanges(project);
  const playback = useProposalFlight(project);
  const q = query();
  if (q.get("follow") === "1") return null;
  if (playback) return (
    <>
      <Tour key={playback.flight.proposal_commit} tour={playback.tour} fromUrl={false} />
      {q.get("caption") !== "0" ? <ProposalSentence playback={playback} /> : null}
      <ProposalGeometry playback={playback} project={project} meta={meta} time={time} />
    </>
  );
  const tour = changes?.tour ?? tourOf(project);
  if (!tour) return null;
  return (
    <>
      <Tour key={changes?.commit ?? "authored"} tour={tour} fromUrl={!changes} />
      {q.get("caption") !== "0" ? changes ? <GeneratedSentence tour={tour} /> : <Sentence tour={tour} numbers={numbers} /> : null}
    </>
  );
}

const layer: LayerDef = { id: "tour", order: 900, Scene };
export default layer;
