import { createContext, useContext } from "react";
import { FLAT_WORLD, type World } from "./types";

export const WorldContext = createContext<World>(FLAT_WORLD);

/** The running base world, for overlays that need ground heights. */
export function useWorld(): World {
  return useContext(WorldContext);
}
