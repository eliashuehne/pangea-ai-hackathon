// The captions of the flight: which sentence a scene shows and how its numbers are filled in.
//
// Rules, carried over from the deck.gl twin (twin/src/tour.js on the branch twin):
// - No number is typed into a caption. `{{id}}` is filled from the number register, and only if the
//   entry is backed (core/numbers.ts). `{{control:<id>.note}}` is the scenario label of a switch.
// - `alt` is the same statement without its number. It is shown while a number of the caption has no
//   backed entry, so a finished sentence never reads "receipt missing".
// - `needs` names the switches a caption talks about. While one of them is not registered (its layer
//   is not in this scene yet), the caption shows `without`: a sentence about the picture without that
//   layer. Without `without` it says that the layer is not in this twin yet.
// This file has no state and touches no DOM; the flight calls `resolveCaption` and shows the result.

import { externalUrl, formatValue, receiptOf, type Numbers } from "../core/numbers";
import type { Control } from "../core/store";

/** The text fields of a scene or of a step inside a scene (twin/tour/tour.json). */
export interface CaptionSource {
  caption?: string | null;
  sub?: string | null;
  alt?: string | null;
  without?: string | null;
  needs?: string | string[];
  /** Switches the small line talks about. While one is missing, the small line is left out. */
  sub_needs?: string | string[];
}

export interface CaptionContext {
  numbers: Pick<Numbers, "get" | "verified">;
  controls: readonly Control[];
}

/** A caption is a row of parts, so the surface can set numbers apart without parsing HTML. */
export type CaptionPart =
  | { kind: "text"; text: string }
  | { kind: "number"; text: string; id: string }
  | { kind: "label"; text: string; id: string }
  | { kind: "missing"; text: string; id: string };

export interface ResolvedCaption {
  /** Which text was taken: the caption, its version without the number, or the one without the layer. */
  variant: "caption" | "alt" | "without" | "layer-missing";
  parts: CaptionPart[];
  sub: CaptionPart[];
  /** Call ids or source URLs of the numbers shown, in order, without repeats. */
  receipts: string[];
  /** The caption and the small line as plain text. */
  text: string;
  subText: string;
}

const PLACEHOLDER = /\{\{\s*([^}]+?)\s*\}\}/g;
const list = (v: string | string[] | undefined) => (v == null ? [] : Array.isArray(v) ? v : [v]);

interface Filled {
  parts: CaptionPart[];
  receipts: string[];
  missing: boolean;
}

function fill(text: string, ctx: CaptionContext): Filled {
  const parts: CaptionPart[] = [];
  const receipts: string[] = [];
  let missing = false;
  let last = 0;
  for (const m of text.matchAll(PLACEHOLDER)) {
    if (m.index > last) parts.push({ kind: "text", text: text.slice(last, m.index) });
    last = m.index + m[0].length;
    const key = m[1];
    if (key.startsWith("control:")) {
      const [id, field = "note"] = key.slice("control:".length).split(".");
      const control = ctx.controls.find((c) => c.id === id);
      const value = control ? (control as unknown as Record<string, unknown>)[field] : undefined;
      if (typeof value === "string" && value) parts.push({ kind: "label", text: value, id });
      else {
        missing = true;
        parts.push({ kind: "missing", text: "label missing", id });
      }
      continue;
    }
    const n = ctx.numbers.verified(key);
    if (!n) {
      missing = true;
      parts.push({ kind: "missing", text: "receipt missing", id: key });
      continue;
    }
    parts.push({ kind: "number", text: formatValue(n.value), id: key });
    const receipt = receiptOf(n) ?? externalUrl(n);
    if (receipt && !receipts.includes(receipt)) receipts.push(receipt);
  }
  if (last < text.length) parts.push({ kind: "text", text: text.slice(last) });
  return { parts, receipts, missing };
}

const plain = (parts: CaptionPart[]) => parts.map((p) => p.text).join("");

/** The ids in `needs` that no layer has registered yet. */
export function missingLayers(needs: string | string[] | undefined, controls: readonly Control[]): string[] {
  return list(needs).filter((id) => !controls.some((c) => c.id === id));
}

/**
 * The caption of a scene, or of a step inside it when the step carries its own text.
 * Returns null when there is nothing to show.
 */
export function resolveCaption(scene: CaptionSource, step: CaptionSource | null | undefined, ctx: CaptionContext): ResolvedCaption | null {
  const own = step && step.caption !== undefined ? step : scene;
  const needs = [...list(scene.needs), ...(own === scene ? [] : list(own.needs))];
  const gone = missingLayers(needs, ctx.controls);

  let variant: ResolvedCaption["variant"] = "caption";
  let text = own.caption ?? null;
  let sub = own.sub ?? null;
  if (gone.length) {
    const without = own.without ?? scene.without ?? null;
    variant = without ? "without" : "layer-missing";
    text = without ?? `The layer "${gone[0]}" is not in this twin yet, so this scene shows the city without it.`;
    sub = null;
  }
  if (!text) return null;

  let main = fill(text, ctx);
  if (main.missing && variant === "caption" && own.alt) {
    main = fill(own.alt, ctx);
    variant = "alt";
  }
  const subGone = sub ? missingLayers(own.sub_needs, ctx.controls).length > 0 : false;
  const small = sub && !subGone ? fill(sub, ctx) : { parts: [], receipts: [], missing: false };
  // A small line whose own number or label is missing is left out: it is a remark, not the statement.
  const subParts = small.missing ? [] : small.parts;
  const receipts = [...main.receipts];
  if (!small.missing) for (const r of small.receipts) if (!receipts.includes(r)) receipts.push(r);
  return { variant, parts: main.parts, sub: subParts, receipts, text: plain(main.parts), subText: plain(subParts) };
}

/** Every text of a scene list that holds a typed digit outside a placeholder. An empty list is the rule. */
export function typedNumbers(scenes: readonly (CaptionSource & { id: string; steps?: CaptionSource[] })[]): string[] {
  const found: string[] = [];
  for (const s of scenes) {
    for (const source of [s, ...(s.steps ?? [])]) {
      for (const field of ["caption", "sub", "alt", "without"] as const) {
        const text = source[field];
        if (text && /\d/.test(text.replace(PLACEHOLDER, ""))) found.push(`${s.id}.${field}`);
      }
    }
  }
  return found;
}
