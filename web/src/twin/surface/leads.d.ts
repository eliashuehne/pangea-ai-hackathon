// Types of leads.js.

import type { SurfaceCard } from "./index.js";

/** The card with `lead` and `compare` added when a rule fits and the card has no sentence of its own. */
export function withLead<T extends SurfaceCard>(card: T): T & SurfaceCard;
