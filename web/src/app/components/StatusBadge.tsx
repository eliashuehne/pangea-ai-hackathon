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

const DOT: Record<ProjectStatus, string> = {
  new: "bg-muted-foreground/60",
  locating: "bg-info",
  not_found: "bg-warning",
  located: "bg-info",
  importing: "bg-info",
  ready: "bg-success",
  failed: "bg-destructive",
};

export function StatusBadge({ status }: { status: ProjectStatus }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[13px] font-medium text-foreground/80">
      <span className={cn("size-2 rounded-full", DOT[status])} aria-hidden />
      {LABEL[status] ?? status}
    </span>
  );
}

export function PassBadge({ pass, children }: { pass: boolean | null; children: React.ReactNode }) {
  const tone =
    pass === null
      ? "border-transparent bg-secondary text-muted-foreground"
      : pass
        ? "border-transparent bg-success/15 text-success"
        : "border-transparent bg-destructive/15 text-destructive";
  return <Badge className={tone}>{children}</Badge>;
}
