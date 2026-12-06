// Types of the surface "one bar" (index.js). README.md describes the members.

export interface SurfaceControl {
  id: string;
  label: string;
  note?: string;
  color?: string;
  key?: string;
  /** "worst" (default) shows in the bar, anything else in the menu. */
  group?: string;
  /** Ids of the number registry. */
  counter?: string | { today?: string; plan?: string };
}

export interface SurfaceOption {
  id: string;
  label: string;
  icon?: string;
  title?: string;
  key?: string;
}

export interface SurfaceFlight {
  running: boolean;
  paused?: boolean;
  generated?: boolean;
  proposal?: boolean;
  holding?: boolean;
  index: number;
  scene_t: number;
  total_t: number;
  total_s: number;
  scenes: { title?: string; duration_s: number }[];
}

export interface SurfaceState {
  mode: "today" | "plan";
  planAlgo?: "default" | "smart";
  planBusy?: boolean;
  on: Record<string, boolean>;
  progress?: Record<string, number>;
  ground?: string | null;
  time?: string | null;
  flight?: SurfaceFlight | null;
}

export interface RegistryNumber {
  id: string;
  value: number | string | null;
  unit: string;
  text: string;
  verified?: boolean;
  call_id?: string | null;
  source?: unknown;
}

/** A logged toolkit call. Only the tool is required: a host may know less than the call log holds. */
export interface LoggedCall {
  tool: string;
  data_version?: string | null;
  ts_utc?: string | null;
  args?: Record<string, unknown>;
  response?: { summary?: string | null };
}

export interface SurfaceHost {
  state(): SurfaceState;
  controls(): SurfaceControl[];
  setMode(mode: "today" | "plan"): void;
  setPlanAlgo?(algo: "default" | "smart"): void;
  toggle(id: string): void;
  setAll(on?: boolean): void;
  numbers: { get(id: string): RegistryNumber | null };
  grounds?(): SurfaceOption[];
  times?(): SurfaceOption[];
  setGround?(id: string): void;
  setTime?(id: string): void;
  toggleFlight?(): void;
  startCityFlight?(): boolean;
  flightChoices?(): ("default" | "smart" | "static")[];
  chooseFlight?(choice: "default" | "smart" | "static"): void;
  closeFlight?(): void;
  flightEvidence?(): void;
  goToScene?(index: number): void;
  select?(card: null): void;
  onChange?(fn: () => void): (() => void) | void;
  receipt?(callId: string): Promise<LoggedCall | null>;
  legends?(): { section: "scene" | "hazards" | "plan"; html: string }[];
  keys?(): { key: string; description: string }[];
  notices?(): { text: string; tone?: string }[];
  /** False until the numbers are there. While false the surface shows only its notices. */
  ready?(): boolean;
  /** Attribution lines that a ground asks for, shown under the bar. */
  credits?(): string[];
  /** Tools of the app that open from the menu (data overview, viewer settings, planner). `on` marks one that is open. */
  saveCity?(): {
    canStart: boolean;
    retry: boolean;
    text: string | null;
    canPlay: boolean;
    /** The utopia draft of the city can be played (GET /utopia). */
    canUtopia?: boolean;
    active: boolean;
    scenes: { id: string; title: string }[];
    warnings: string[];
    start(): void;
    play(scene?: string): void;
    /** Plays the utopia draft: new parks, moves out of the zones, the city from above, then today and after. */
    utopia?(): void;
    close(): void;
    hasEvidence(): boolean;
    evidence(): void;
  };
  tools?(): { id: string; label: string; on?: boolean }[];
  openTool?(id: string): void;
  /** A tool that has the screen with controls of its own. While it does, the surface steps away and shows a way back. */
  tool?(): { label: string } | null;
  closeTool?(): void;
  /** Other pages of the app, listed at the end of the menu. */
  links?(): { label: string; href: string }[];
  /** Opens a link of `links` without a reload. Without it the browser follows the link. */
  open?(href: string): void;
  /** One sentence on how to move the camera, for the sheet "About the data". */
  hint?: string;
  cityName?: string;
  figures?: Record<string, string>;
}

export interface SurfaceCard {
  kicker?: string;
  title?: string;
  rows?: unknown[];
  note?: string;
  source?: string;
  /** The sentence of the object: a string, or strings and pointers at rows. */
  lead?: unknown;
  compare?: unknown;
}

export interface Surface {
  update(): void;
  frame(): void;
  object(card: SurfaceCard | null): void;
  caption(html?: string | null): void;
  toast(text: string, ms?: number): void;
  slot(name: string, options?: { hidden?: boolean }): HTMLElement;
  setHidden(hidden?: boolean): void;
  about(show?: boolean): void;
  closeTransient(): void;
  destroy(): void;
}

export function createSurface(root: HTMLElement, host: SurfaceHost): Surface;
