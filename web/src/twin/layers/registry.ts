// Finds every layer folder and registers its switches. Adding a layer means adding a folder
// web/src/twin/layers/<id>/ with an index.tsx; this file and Twin.tsx stay as they are.

import { twin } from "../core/store";
import type { LayerDef } from "./types";

const found = import.meta.glob<{ default?: LayerDef }>("./*/index.{ts,tsx}", { eager: true });

export const LAYERS: LayerDef[] = Object.values(found)
  .map((m) => m.default)
  .filter((l): l is LayerDef => !!l && typeof l.id === "string")
  .sort((a, b) => (a.order ?? 100) - (b.order ?? 100) || a.id.localeCompare(b.id));

for (const layer of LAYERS) if (layer.controls) twin.register(layer.controls);
