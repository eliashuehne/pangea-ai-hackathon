// The caption of the flight on screen. It draws what captions.ts resolves and keeps no state:
// the flight passes the scene and the step it is in.
//
//   <Caption scene={scene} step={step} numbers={numbers} />
//
// `?caption=0` hides it, for takes without text. The type grows with the window, so the sentence
// reads the same in a recording at 1600 by 900 as on a laptop.

import { useMemo } from "react";

import type { Numbers } from "../core/numbers";
import { twin, useTwin } from "../core/store";
import { resolveCaption, type CaptionPart, type CaptionSource } from "./captions";

export { resolveCaption as captionFor } from "./captions";

const HIDDEN = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("caption") === "0";

function Parts({ parts }: { parts: CaptionPart[] }) {
  return (
    <>
      {parts.map((p, i) =>
        p.kind === "number" ? (
          <b key={i} className="font-semibold tabular-nums" data-number={p.id}>
            {p.text}
          </b>
        ) : p.kind === "missing" ? (
          <span key={i} className="rounded-full border border-amber-600/50 px-2 text-[0.6em] text-amber-700" title={p.id}>
            {p.text}
          </span>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </>
  );
}

export interface CaptionProps {
  scene: CaptionSource | null | undefined;
  step?: CaptionSource | null;
  numbers: Pick<Numbers, "get" | "verified">;
}

export function Caption({ scene, step, numbers }: CaptionProps) {
  // A layer that registers its switch adds a key to `on`: the caption then changes from the text
  // without the layer to the text of the scene.
  const registered = useTwin((s) => Object.keys(s.on).length);
  const caption = useMemo(
    () => (scene ? resolveCaption(scene, step, { numbers, controls: twin.controls() }) : null),
    // `registered` is the trigger: twin.controls() returns the same array while it grows.
    [scene, step, numbers, registered],
  );
  if (HIDDEN || !caption) return null;
  return (
    <div
      id="caption"
      data-variant={caption.variant}
      className="pointer-events-none absolute bottom-8 left-1/2 z-20 w-max max-w-[min(62rem,calc(100%-5rem))] -translate-x-1/2 rounded-2xl border border-black/5 bg-white/85 px-6 py-3 text-center text-[clamp(16px,1.3vw,26px)] leading-snug text-neutral-900 shadow-lg backdrop-blur-md"
    >
      <Parts parts={caption.parts} />
      {(caption.sub.length > 0 || caption.receipts.length > 0) && (
        <small className="mt-1 block text-[0.62em] text-neutral-500">
          <Parts parts={caption.sub} />
          {caption.sub.length > 0 && caption.receipts.length > 0 && " · "}
          {caption.receipts.map((r, i) => (
            <span key={r} className="font-mono">
              {i > 0 && ", "}
              {r.startsWith("http") ? "source " : "receipt "}
              {r}
            </span>
          ))}
        </small>
      )}
    </div>
  );
}
