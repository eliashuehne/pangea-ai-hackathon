// The surface "one bar" as a React component over the three.js scene. Draft: Twin.tsx does not
// render it yet. README.md lists the lines Twin.tsx would add and what the scene still lacks.
//
// The surface itself is plain HTML and CSS (index.js). This component only mounts it, hands it the
// state of the scene through host.js, and tells it after every render that the state may have changed.

import { useEffect, useRef } from "react";
import { createSurface, type Surface as SurfaceHandle } from "./index.js";
import { sceneHost, type Scene, type SceneState } from "./host.js";
import "./surface.css";

export interface SurfaceProps extends Omit<Scene, "get" | "numbers"> {
  /** The current state of the scene. Twin.tsx passes it on every render. */
  state: SceneState;
  /** The verified numbers of the project, as getNumbers() returns them. */
  numbers?: ReturnType<Scene["numbers"]>;
}

export function Surface(props: SurfaceProps) {
  const root = useRef<HTMLDivElement>(null);
  const latest = useRef(props);
  latest.current = props;
  const handle = useRef<SurfaceHandle | null>(null);

  // Mount once per project. The host reads the latest props, so it never holds stale state.
  useEffect(() => {
    const node = root.current;
    if (!node) return;
    const surface = createSurface(
      node,
      sceneHost({
        project: latest.current.project,
        cityName: latest.current.cityName,
        get: () => latest.current.state,
        setScenario: (s) => latest.current.setScenario(s),
        setHazards: (u) => latest.current.setHazards(u),
        changeView: (v) => latest.current.changeView(v),
        setGroundMode: (m) => latest.current.setGroundMode(m),
        numbers: () => latest.current.numbers,
        receipts: () => latest.current.receipts(),
      }),
    );
    handle.current = surface;
    surface.update();
    return () => {
      surface.destroy();
      handle.current = null;
    };
  }, [props.project]);

  // After every render of the scene its state may have changed.
  useEffect(() => {
    handle.current?.update();
  });

  return <div ref={root} />;
}
