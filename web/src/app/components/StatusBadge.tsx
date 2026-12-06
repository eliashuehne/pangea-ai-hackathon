import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { ProjectStatus } from "../api/types";

const LABEL: Record<ProjectStatus, string> = {
  new: "New",
  locating: "Finding city",
  not_found: "City not found",
  located: "City checked",
  importing: "Importing",
  ready: "Ready",
  failed: "Failed",
};

const TONE: Record<ProjectStatus, string> = {
  new: "border-border text-muted-foreground",
  locating: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  not_found: "border-warning/40 bg-warning/10 text-warning",
  located: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  importing: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  ready: "border-success/40 bg-success/10 text-success",
  failed: "border-destructive/40 bg-destructive/10 text-destructive",
};

export function StatusBadge({ status }: { status: ProjectStatus }) {
  return (
    <Badge variant="outline" className={cn(TONE[status])}>
      {LABEL[status] ?? status}
    </Badge>
  );
}

export function PassBadge({ pass, children }: { pass: boolean | null; children: React.ReactNode }) {
  const tone =
    pass === null
      ? "border-border text-muted-foreground"
      : pass
        ? "border-success/40 bg-success/10 text-success"
        : "border-destructive/40 bg-destructive/10 text-destructive";
  return (
    <Badge variant="outline" className={tone}>
      {children}
    </Badge>
  );
}
