import { Check, Loader2, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ProjectStatus } from "../api/types";

const STEPS = ["Find city", "Check hazards", "Import data", "Explore in 3D"];

type StepState = "done" | "active" | "busy" | "error" | "todo";

function stepStates(status: ProjectStatus, failedKind: string | undefined): StepState[] {
  switch (status) {
    case "new":
      return ["active", "todo", "todo", "todo"];
    case "locating":
      return ["busy", "busy", "todo", "todo"];
    case "not_found":
      return ["error", "todo", "todo", "todo"];
    case "located":
      return ["done", "done", "active", "todo"];
    case "importing":
      return ["done", "done", "busy", "todo"];
    case "ready":
      return ["done", "done", "done", "active"];
    case "failed":
      return failedKind === "locate"
        ? ["error", "todo", "todo", "todo"]
        : ["done", "done", "error", "todo"];
  }
}

export function Stepper({ status, failedKind }: { status: ProjectStatus; failedKind?: string }) {
  const states = stepStates(status, failedKind);
  return (
    <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label="Project steps">
      {STEPS.map((label, index) => {
        const state = states[index];
        return (
          <li
            key={label}
            aria-current={state === "active" || state === "busy" ? "step" : undefined}
            className={cn(
              "bg-card flex items-center gap-3 rounded-lg border px-3 py-2.5 text-sm font-medium shadow-xs",
              state === "done" && "border-success/35 text-foreground",
              (state === "active" || state === "busy") && "border-info/50 bg-info/5 text-foreground",
              state === "error" && "border-destructive/50 bg-destructive/5 text-foreground",
              state === "todo" && "text-muted-foreground",
            )}
          >
            <span
              className={cn(
                "flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-medium",
                state === "done" && "border-success bg-success/15 text-success",
                (state === "active" || state === "busy") && "border-info text-info",
                state === "error" && "border-destructive text-destructive",
              )}
            >
              {state === "done" ? (
                <Check className="size-3.5" />
              ) : state === "busy" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : state === "error" ? (
                <X className="size-3.5" />
              ) : (
                index + 1
              )}
            </span>
            {label}
          </li>
        );
      })}
    </ol>
  );
}
