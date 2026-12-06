// What another part of the twin may ask of the surface, under the names of ctx.ui in the deck.gl twin:
// shared.ui.caption(html), .toast(text), .setHidden(hidden?), .about(show?), .slot(name).
// A call that comes before the surface is mounted is kept: the caption and the hidden state apply
// as soon as it mounts.

import { shared } from "../core/expose";
import type { Surface } from "./index.js";

let surface: Surface | null = null;
let caption = "";
// ?ui=0 hides everything but the caption, for recording (as in the deck.gl twin).
let hidden = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("ui") === "0";

export const ui = {
  /** The caption of the flight as HTML, shown as #caption above the bar. Nothing removes it. */
  caption(html?: string | null) {
    caption = html || "";
    surface?.caption(caption);
  },
  toast(text: string, ms?: number) {
    surface?.toast(text, ms);
  },
  /** Hides everything but the caption, or shows it again. Without an argument it switches. */
  setHidden(value?: boolean) {
    hidden = value ?? !hidden;
    surface?.setHidden(hidden);
  },
  /** Opens or closes the sheet "About the data". */
  about(show?: boolean) {
    surface?.about(show);
  },
  /** An element under the statement for the own buttons or pictures of a part. Null before the surface is mounted. */
  slot(name: string, options?: { hidden?: boolean }): HTMLElement | null {
    return surface ? surface.slot(name, options) : null;
  },
};

shared.ui = ui;

/** mount.tsx hands over the mounted surface, and null when it unmounts. */
export function connect(mounted: Surface | null) {
  surface = mounted;
  if (!mounted) return;
  mounted.setHidden(hidden);
  if (caption) mounted.caption(caption);
}
