import { RefreshCw, TriangleAlert } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useLayers, useNumbers, useStartImport } from "../../api/hooks";
import type { ProjectDetail } from "../../api/types";
import { formatInt } from "../../lib/format";
import { PanelSection } from "./PanelSection";

export function skippedSteps(message: string | null | undefined): string[] {
  if (!message?.startsWith("Skipped:")) return [];
  return message
    .slice("Skipped:".length)
    .split(" | ")
    .map((part) => part.trim())
    .filter(Boolean);
}

export function ReadyPanel({ project }: { project: ProjectDetail }) {
  const layers = useLayers(project.id, true);
  const numbers = useNumbers(project.id, true);
  const reimport = useStartImport(project.id);
  const skipped = skippedSteps(project.latest_job?.message);
  const otherMessage = skipped.length === 0 ? project.latest_job?.message : null;

  return (
    <PanelSection title="Data imported">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted-foreground text-sm">
          Revision {project.revision ?? "n/a"} holds {layers.data ? layers.data.layers.length : "the"} layers
          and {numbers.data ? formatInt(numbers.data.numbers.length) : "the"} numbers of this project.
        </p>
        <Button variant="outline" size="sm" onClick={() => reimport.mutate()} disabled={reimport.isPending}>
          <RefreshCw className={reimport.isPending ? "animate-spin" : undefined} /> Import again
        </Button>
      </div>
      {skipped.length > 0 ? (
        <Alert className="border-warning/40">
          <TriangleAlert className="text-warning" />
          <AlertTitle>The import skipped {skipped.length} steps</AlertTitle>
          <AlertDescription>
            <ul className="list-disc space-y-1 pl-4">
              {skipped.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      ) : otherMessage ? (
        <p className="text-muted-foreground text-sm">{otherMessage}</p>
      ) : null}
    </PanelSection>
  );
}
