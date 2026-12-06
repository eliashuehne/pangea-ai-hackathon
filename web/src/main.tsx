import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Projects } from "./projects/Projects";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <header className="masthead">
      <div className="page-width">
        <h1>Digital Twin</h1>
      </div>
    </header>
    <main className="page-width">
      <Projects />
    </main>
  </StrictMode>,
);
