// Which project has a flight, and which scene list plays.
//
// A project brings its scene lists as files: projects/<project>/<list>.json, with the way into each scene
// either inside the list (`camera`) or in projects/<project>/<list>.camera.json. Camera values, places and
// sentences are data of the project; the player (engine.ts) holds none of them. A project without a folder
// has no flight: the keys do nothing and no caption shows.
//
// The list "tour" is the flight. ?tour=<list> plays another list, ?shot=<n> the list "film".

import { useSyncExternalStore } from "react";
import { typedNumbers } from "./captions";
import { createTour, type CameraPlan, type TourEngine, type TourFile, type TourState } from "./engine";

const found = import.meta.glob<{ default: unknown }>("./projects/*/*.json", { eager: true });

/** project -> list name -> file */
const LISTS = new Map<string, Map<string, unknown>>();
for (const [path, module] of Object.entries(found)) {
  const [, project, file] = /^\.\/projects\/([^/]+)\/(.+)\.json$/.exec(path) ?? [];
  if (!project) continue;
  if (!LISTS.has(project)) LISTS.set(project, new Map());
  LISTS.get(project)?.set(file, module.default);
}

/** The list the address asks for: ?tour=<list> any list, else ?shot=<n> the film, else the flight. */
export function wantedList(search: string): string {
  const q = new URLSearchParams(search);
  // ?tour=<list>&shot=<id> plays one scene of another list from its own first frame (recorded takes).
  return q.get("tour") ?? (q.has("shot") ? "film" : "tour");
}

/** The projects that have a flight, and the lists of each. */
export const tourLists = (): Record<string, string[]> =>
  Object.fromEntries([...LISTS].map(([project, lists]) => [project, [...lists.keys()].filter((name) => !name.endsWith(".camera"))]));

const made = new Map<string, TourEngine | null>();

/** The flight of a project, or null if it has none. One flight per project and page. */
export function tourOf(project: string): TourEngine | null {
  const search = typeof window === "undefined" ? "" : window.location.search;
  const name = wantedList(search);
  const jury = name === "tour" && new URLSearchParams(search).get("jury") === "1";
  const key = JSON.stringify([project, name, jury]);
  if (!made.has(key)) {
    const lists = LISTS.get(project);
    const original = lists?.get(name) as TourFile | undefined;
    const file = original && jury
      ? { ...original, rate: original.scenes.reduce((sum, scene) => sum + scene.duration_s, 0) / 180 }
      : original;
    const tour = file ? createTour(file, file.camera ?? (lists?.get(`${name}.camera`) as CameraPlan | undefined) ?? {}) : null;
    if (tour) {
      const problems = [...tour.problems, ...typedNumbers(tour.scenes).map((where) => `${where} has a typed number in its text`)];
      if (problems.length) console.warn(`[twin] flight "${name}" of ${project}: ${problems.join("; ")}`);
    } else if (lists && name !== "tour") console.warn(`[twin] flight: ${project} has no scene list "${name}"`);
    made.set(key, tour);
  }
  return made.get(key) ?? null;
}

/** The state of a flight in a component. Re-renders on discrete changes (scene, step, play, pause). */
export function useTourState(tour: TourEngine): TourState {
  return useSyncExternalStore(tour.subscribe, tour.get);
}
