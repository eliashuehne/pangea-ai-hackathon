import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Twin } from "./twin/Twin";
import "./styles.css";
import "./twin/twin.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Twin project="valencia" />
  </StrictMode>,
);
