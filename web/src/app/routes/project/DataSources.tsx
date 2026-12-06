import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { api } from "../../api/client";
import { keys } from "../../api/hooks";
import type { ProjectDetail } from "../../api/types";
import { AgreementBox } from "./AgreementBox";
import { PanelSection } from "./PanelSection";

export function DataSources({ project }: { project: ProjectDetail }) {
  const id = project.id;
  const inventory = useQuery({ queryKey: keys.inventory(id), queryFn: () => api.getInventory(id) });

  return (
    <PanelSection title="Data sources">
      {inventory.isPending ? <p role="status">Loading data sources…</p> : null}
      {inventory.isError ? <p role="alert">Could not load data sources.</p> : null}
      {inventory.data?.data_version ? <p className="text-muted-foreground text-sm">Data version {inventory.data.data_version}</p> : null}
      {inventory.data?.topics.map((topic) => (
        <Collapsible key={topic.key} className="border-border rounded-md border">
          <CollapsibleTrigger className="group flex w-full cursor-pointer items-center gap-2 px-4 py-3 text-left font-medium">
            <ChevronRight className="size-4 shrink-0 transition-transform group-data-[state=open]:rotate-90" />
            {topic.title}
            {(() => {
              const toCheck = topic.items.reduce(
                (n, item) => n + (item.comparisons ?? []).filter((c) => c.verdict === "partial" || c.verdict === "disagree").length,
                0,
              );
              return toCheck ? (
                <Badge variant="outline" className="ml-2 border-warning/40 bg-warning/10 text-warning">
                  {toCheck} to check
                </Badge>
              ) : null;
            })()}
          </CollapsibleTrigger>
          <CollapsibleContent>
          <ul className="divide-y px-4">
            {topic.items.map((item) => (
              <li key={item.key} className="grid gap-1 py-3 text-sm">
                <p className="font-medium">{item.title}</p>
                {item.status !== "available" ? <p className="text-muted-foreground capitalize">{item.status}</p> : null}
                {item.summary ? <p>{item.summary}</p> : null}
                {item.sources.map((source, index) => (
                  <p key={`${source.label}-${index}`} className="text-muted-foreground">
                    {[source.label, source.license, source.attribution].filter(Boolean).join(" · ")}
                    {source.call_ids.length ? <span className="ml-2 break-all font-mono text-xs">{source.call_ids.join(", ")}</span> : null}
                  </p>
                ))}
                {(item.comparisons ?? []).map((comparison) => (
                  <AgreementBox key={comparison.key} comparison={comparison} />
                ))}
              </li>
            ))}
          </ul>
          </CollapsibleContent>
        </Collapsible>
      ))}
    </PanelSection>
  );
}
