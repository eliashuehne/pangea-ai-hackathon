import { ChevronRight } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Skeleton } from "@/components/ui/skeleton";
import { useLayers } from "../../api/hooks";
import type { ProjectDetail, Receipt } from "../../api/types";
import { ReceiptChip } from "../../components/ReceiptChip";

export function LayersSection({ project, receipts }: { project: ProjectDetail; receipts: Map<string, Receipt> }) {
  const layers = useLayers(project.id, true);
  return (
    <Collapsible>
      <CollapsibleTrigger className="group flex w-full cursor-pointer items-center gap-2 text-left">
        <ChevronRight className="size-4 shrink-0 transition-transform group-data-[state=open]:rotate-90" />
        <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">
          Layers{layers.data ? ` (${layers.data.layers.length})` : ""}
        </h3>
      </CollapsibleTrigger>
      <CollapsibleContent className="grid gap-3 pt-3">
        <p className="text-muted-foreground text-sm">
          The viewer loads each layer from /api/v1/projects/{project.id}/layers.
        </p>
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
      </CollapsibleContent>
    </Collapsible>
  );
}
