// Which project has a flight. The scene list is written for one city (its coordinates and number ids),
// so a project without an entry here has no flight: the keys do nothing and no bar is shown.

import { useSyncExternalStore } from "react";
import cameraFile from "./camera.json";
import { typedNumbers } from "./captions";
import { createTour, type CameraPlan, type TourEngine, type TourFile, type TourState } from "./engine";
import tourFile from "./tour.json";

const FILES: Record<string, { tour: TourFile; camera: CameraPlan }> = {
  valencia: { tour: tourFile as unknown as TourFile, camera: cameraFile as CameraPlan },
};

const made = new Map<string, TourEngine | null>();

/** The flight of a project, or null if it has none. One flight per project and page. */
export function tourOf(project: string): TourEngine | null {
  if (!made.has(project)) {
    const files = FILES[project];
    const tour = files ? createTour(files.tour, files.camera) : null;
    if (tour) {
      const problems = [...tour.problems, ...typedNumbers(tour.scenes).map((where) => `${where} has a typed number in its text`)];
      if (problems.length) console.warn(`[twin] flight: ${problems.join("; ")}`);
    }
    made.set(project, tour);
  }
  return made.get(project) ?? null;
}

/** The state of a flight in a component. Re-renders on discrete changes (scene, step, play, pause). */
export function useTourState(tour: TourEngine): TourState {
  return useSyncExternalStore(tour.subscribe, tour.get);
}
