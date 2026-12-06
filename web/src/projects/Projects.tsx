import { useEffect, useState } from "react";
import { getProjects, type Project } from "./api";

type ProjectState =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ready"; projects: Project[] };

export function Projects() {
  const [state, setState] = useState<ProjectState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const request = new AbortController();

    getProjects(request.signal)
      .then((projects) => {
        if (!request.signal.aborted) {
          setState({ status: "ready", projects });
        }
      })
      .catch(() => {
        if (!request.signal.aborted) {
          setState({ status: "error" });
        }
      });

    return () => request.abort();
  }, [attempt]);

  function retry() {
    setState({ status: "loading" });
    setAttempt((previous) => previous + 1);
  }

  return (
    <section aria-labelledby="projects-heading">
      <h2 id="projects-heading">Projects</h2>
      <div role="status">
        {state.status === "loading" ? <p>Loading projects…</p> : null}
        {state.status === "ready" && state.projects.length === 0 ? (
          <p>No projects yet.</p>
        ) : null}
      </div>
      {state.status === "error" ? (
        <div className="error">
          <p role="alert">Could not load projects.</p>
          <button type="button" onClick={retry}>Retry</button>
        </div>
      ) : null}
      {state.status === "ready" && state.projects.length > 0 ? (
        <ul className="projects" role="list">
          {state.projects.map((project) => (
            <li key={project.id}>
              <h3>{project.name}</h3>
              <dl>
                <dt>Boundary reference</dt>
                <dd>{project.boundary_ref}</dd>
              </dl>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
