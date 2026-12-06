import { Box, Layers, RefreshCw, TriangleAlert } from "lucide-react";
import { Link } from "react-router";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useLayers, useNumbers, useStartImport } from "../../api/hooks";
import type { ProjectDetail, Receipt } from "../../api/types";
import { ReceiptChip } from "../../components/ReceiptChip";
import { formatInt } from "../../lib/format";

export function skippedSteps(message: string | null | undefined): string[] {
  if (!message?.startsWith("Skipped:")) return [];
  return message
    .slice("Skipped:".length)
    .split(" | ")
    .map((part) => part.trim())
    .filter(Boolean);
}

export function ReadyPanel({ project, receipts }: { project: ProjectDetail; receipts: Map<string, Receipt> }) {
  const layers = useLayers(project.id, true);
  const numbers = useNumbers(project.id, true);
  const reimport = useStartImport(project.id);
  const skipped = skippedSteps(project.latest_job?.message);
  const otherMessage = skipped.length === 0 ? project.latest_job?.message : null;

  return (
    <div className="grid gap-4">
      <Card className="gap-4">
        <CardHeader className="max-sm:has-data-[slot=card-action]:grid-cols-1">
          <CardTitle>Data imported</CardTitle>
          <CardDescription>
            Revision {project.revision ?? "n/a"} holds {layers.data ? layers.data.layers.length : "the"} layers
            and {numbers.data ? formatInt(numbers.data.numbers.length) : "the"} numbers of this project.
          </CardDescription>
          <CardAction className="flex flex-wrap gap-2 max-sm:col-start-1 max-sm:row-span-1 max-sm:row-start-3 max-sm:justify-self-start">
            <Button variant="outline" onClick={() => reimport.mutate()} disabled={reimport.isPending}>
              <RefreshCw className={reimport.isPending ? "animate-spin" : undefined} /> Import again
            </Button>
            <Button asChild>
              <Link to={`/projects/${encodeURIComponent(project.id)}/twin`}>
                <Box /> Open 3D twin
              </Link>
            </Button>
          </CardAction>
        </CardHeader>
        {skipped.length > 0 ? (
          <CardContent>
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
          </CardContent>
        ) : otherMessage ? (
          <CardContent>
            <p className="text-muted-foreground text-sm">{otherMessage}</p>
          </CardContent>
        ) : null}
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Layers className="size-4 text-sky-400" aria-hidden /> Layers
          </CardTitle>
          <CardDescription>The viewer loads each layer from /api/v1/projects/{project.id}/layers.</CardDescription>
        </CardHeader>
        <CardContent>
          {layers.isPending ? (
            <div className="grid gap-2">
              {[0, 1, 2].map((index) => (
                <Skeleton key={index} className="h-10" />
              ))}
            </div>
          ) : layers.isError ? (
            <p className="text-destructive text-sm">Could not load layers: {layers.error.message}</p>
          ) : (
            <ul className="divide-y" role="list">
              {layers.data.layers.map((layer) => (
                <li key={layer.key} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <div>
                    <p className={layer.available ? "font-medium" : "text-muted-foreground font-medium"}>
                      {layer.title}
                      {layer.available ? "" : " (not available)"}
                    </p>
                    <p className="text-muted-foreground font-mono text-xs">{layer.key}</p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {layer.receipt_ids.map((callId) => (
                      <ReceiptChip key={callId} callId={callId} receipts={receipts} />
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
