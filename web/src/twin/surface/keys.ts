// The keys of the twin, as in the deck.gl twin: keys.on(key, fn, description). One listener on the
// window serves every key, and the sheet "About the data" lists what is bound.
//
// A part of the twin that wants a key imports `keys` from here (a flight: keys.on("space", ...)).
// A switch needs no call: its key is the `key` of its control, and a worst case without one gets the
// next free digit in the order of the bar.

import { twin, type Control } from "../core/store";
import { shared } from "../core/expose";

interface Binding {
  fn: () => void;
  description: string;
}

const bound = new Map<string, Binding>();
// The switches that show for this project. The host sets it; until then every registered switch counts.
let shown: () => Control[] = () => twin.controls();
/** The host names the switches that show, so the digits follow the bar. */
export function showSwitches(fn: () => Control[]) {
  shown = fn;
}

const NAMES: Record<string, string> = { " ": "space", spacebar: "space", arrowleft: "left", arrowright: "right", arrowup: "up", arrowdown: "down", esc: "escape" };
const norm = (key: string) => {
  const k = key.toLowerCase();
  return NAMES[k] ?? k;
};

const isWorst = (c: Control) => (c.group ?? "worst") === "worst";

/** The key of every switch: its own `key`, else for a worst case the next free digit from 1. */
export function switchKeys(controls: Control[] = shown()): Map<string, string> {
  const out = new Map<string, string>();
  const taken = new Set<string>(bound.keys());
  for (const c of controls) {
    if (!c.key) continue;
    out.set(c.id, norm(c.key));
    taken.add(norm(c.key));
  }
  let digit = 1;
  for (const c of controls) {
    if (out.has(c.id) || !isWorst(c)) continue;
    while (digit <= 9 && taken.has(String(digit))) digit++;
    if (digit > 9) break;
    out.set(c.id, String(digit));
    taken.add(String(digit));
  }
  return out;
}

function onKeyDown(e: KeyboardEvent) {
  if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
  const target = e.target as HTMLElement | null;
  if (target && (target.isContentEditable || /^(input|textarea|select)$/i.test(target.tagName))) return;
  // A dialog of the app has the keyboard while it is open (Esc closes it): the keys of the twin wait.
  if (document.querySelector('dialog[open], [role="dialog"][data-state="open"]')) return;
  const key = norm(e.key);
  const binding = bound.get(key);
  if (binding) {
    e.preventDefault();
    binding.fn();
    return;
  }
  for (const [id, k] of switchKeys()) {
    if (k !== key) continue;
    e.preventDefault();
    twin.toggle(id);
    return;
  }
}

let listening = false;
function listen() {
  if (listening || typeof window === "undefined") return;
  listening = true;
  window.addEventListener("keydown", onKeyDown);
}

export const keys = {
  /** Binds a key. Returns a function that takes the binding away again. A later call for the same key wins. */
  on(key: string, fn: () => void, description = ""): () => void {
    listen();
    const k = norm(key);
    const binding = { fn, description };
    bound.set(k, binding);
    return () => {
      if (bound.get(k) === binding) bound.delete(k);
    };
  },
  /** Every key with what it does, the switches first: for the sheet "About the data". */
  list(): { key: string; description: string }[] {
    const controls = shown();
    const byId = new Map(controls.map((c) => [c.id, c]));
    const out = [...switchKeys(controls)].map(([id, key]) => ({ key, description: `${byId.get(id)?.label ?? id} on / off` }));
    for (const [key, b] of bound) if (b.description) out.push({ key, description: b.description });
    return out;
  },
};

shared.keys = keys;
