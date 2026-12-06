// The sentence of the current scene on screen. Which text shows and how its numbers are filled in is
// decided in captions.ts; this file only draws the result. ?caption=0 hides it, for clean plates.
// No backdrop blur here: it costs a recorder about 120 ms per picture.

import { useMemo } from "react";
import type { NumberEntry } from "../api";
import { createNumbers } from "../core/numbers";
import { twin, useTwin } from "../core/store";
import { resolveCaption, type CaptionPart } from "./captions";
import type { TourEngine } from "./engine";
import { tourOf, useTourState } from "./tours";

function Parts({ parts }: { parts: CaptionPart[] }) {
  return parts.map((p, i) =>
    p.kind === "number" ? (
      <b key={i} className="font-semibold tabular-nums">{p.text}</b>
    ) : p.kind === "missing" ? (
      <span key={i} title={p.id} className="bg-muted text-muted-foreground rounded px-1.5 py-0.5 text-[0.7em]">{p.text}</span>
    ) : (
      <span key={i}>{p.text}</span>
    ),
  );
}

/** A call id is shown as it is, a source URL by its host. */
const receiptLabel = (r: string) => {
  if (!/^https?:/.test(r)) return `receipt ${r}`;
  try {
    return `source ${new URL(r).hostname}`;
  } catch {
    return "source";
  }
};

function Shown({ tour, project, numbers, raised }: { tour: TourEngine; project: string; numbers: NumberEntry[]; raised: boolean }) {
  const state = useTourState(tour);
  useTwin((s) => s.on); // a layer that registers its switches later changes what a caption can say
  const register = useMemo(() => createNumbers(numbers, project), [numbers, project]);
  const c = state.caption;
  if (!c) return null;
  const scene = tour.scenes[c.scene];
  const shown = resolveCaption(scene, c.step == null ? null : scene.steps[c.step], { numbers: register, controls: twin.controls() });
  if (!shown) return null;
  return (
    <div className={`pointer-events-none absolute right-0 flex justify-center px-6 ${raised ? "bottom-32 left-0 md:left-84" : "bottom-8 left-0"}`}>
      <div id="tour-caption" data-scene={scene.id} data-variant={shown.variant} className="border-border/70 bg-background/95 max-w-3xl rounded-xl border px-5 py-3 shadow-lg">
        <p className="text-lg leading-snug text-balance">
          <Parts parts={shown.parts} />
        </p>
        {shown.sub.length ? (
          <p className="text-muted-foreground mt-1.5 text-xs leading-snug">
            <Parts parts={shown.sub} />
          </p>
        ) : null}
        {shown.receipts.length ? <p className="text-muted-foreground mt-1 font-mono text-[10px]">{shown.receipts.map(receiptLabel).join(" · ")}</p> : null}
      </div>
    </div>
  );
}

/** `raised`: the surface is shown, so leave room for the flight bar under the caption and for the panel on the left. */
export function TourCaption({ project, numbers, raised }: { project: string; numbers?: NumberEntry[]; raised: boolean }) {
  const tour = tourOf(project);
  const off = useMemo(() => new URLSearchParams(window.location.search).get("caption") === "0", []);
  // Without the register no number can be shown, so the caption waits for it.
  if (!tour || off || !numbers) return null;
  return <Shown tour={tour} project={project} numbers={numbers} raised={raised} />;
}
