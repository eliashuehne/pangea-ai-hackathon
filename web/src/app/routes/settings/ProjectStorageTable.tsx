import { ChevronRight, ExternalLink, Loader2, RefreshCw, Trash2 } from "lucide-react";
import { Fragment, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { isBusy, useAdminDeleteProject, useAdminStartImport } from "../../api/hooks";
import type { ProjectStorage, StorageGroup } from "../../api/types";
import { StatusBadge } from "../../components/StatusBadge";
import { formatBytes, formatInt, formatTime } from "../../lib/format";

// Order and colour of the parts of a project in the size bar and the detail rows.
export const GROUPS: { key: StorageGroup | "stored"; label: string; tone: string }[] = [
  { key: "map", label: "Map features", tone: "bg-primary" },
  { key: "history", label: "Edit history", tone: "bg-info" },
  { key: "city", label: "3D city", tone: "bg-success" },
  { key: "stored", label: "Stored files", tone: "bg-warning" },
  { key: "numbers", label: "Numbers", tone: "bg-destructive/70" },
  { key: "receipts", label: "Receipts", tone: "bg-muted-foreground/60" },
  { key: "files", label: "File records", tone: "bg-muted-foreground/40" },
  { key: "revisions", label: "Revisions", tone: "bg-muted-foreground/40" },
  { key: "jobs", label: "Jobs", tone: "bg-muted-foreground/30" },
  { key: "other", label: "Other", tone: "bg-muted-foreground/30" },
];

function groupBytes(project: ProjectStorage): Map<string, number> {
  const sizes = new Map<string, number>([["stored", project.file_bytes]]);
  for (const table of project.tables) sizes.set(table.group, (sizes.get(table.group) ?? 0) + table.bytes);
  return sizes;
}

function SizeBar({ project }: { project: ProjectStorage }) {
  const sizes = groupBytes(project);
  const total = project.total_bytes || 1;
  return (
    <div className="bg-muted flex h-1.5 w-full min-w-24 overflow-hidden rounded-full" aria-hidden>
      {GROUPS.map(({ key, tone }) => {
        const share = (sizes.get(key) ?? 0) / total;
        return share > 0 ? <span key={key} className={tone} style={{ width: `${share * 100}%` }} /> : null;
      })}
    </div>
  );
}

function Details({ project }: { project: ProjectStorage }) {
  const sizes = groupBytes(project);
  return (
    <div className="grid gap-4 py-2 md:grid-cols-[minmax(0,16rem)_1fr]">
      <ul className="grid content-start gap-1.5 text-sm">
        {GROUPS.filter(({ key }) => (sizes.get(key) ?? 0) > 0).map(({ key, label, tone }) => (
          <li key={key} className="flex items-center gap-2">
            <span className={cn("size-2 rounded-full", tone)} aria-hidden />
            <span>{label}</span>
            <span className="text-muted-foreground ml-auto font-mono text-xs">{formatBytes(sizes.get(key))}</span>
          </li>
        ))}
        {project.shared_file_bytes > 0 ? (
          <li className="text-muted-foreground text-xs">
            {formatBytes(project.shared_file_bytes)} of the files are also used by another project and stay when this
            one is deleted.
          </li>
        ) : null}
      </ul>
      <div className="grid content-start gap-1 text-xs">
        <div className="text-muted-foreground grid grid-cols-[1fr_auto_auto] gap-x-4 font-medium">
          <span>Table</span>
          <span className="text-right">Rows</span>
          <span className="w-20 text-right">Size</span>
        </div>
        {project.tables.map((table) => (
          <div key={table.table} className="grid grid-cols-[1fr_auto_auto] gap-x-4">
            <span className="font-mono">{table.table}</span>
            <span className="text-right tabular-nums">{formatInt(table.rows)}</span>
            <span className="w-20 text-right tabular-nums">{formatBytes(table.bytes)}</span>
          </div>
        ))}
        <div className="grid grid-cols-[1fr_auto_auto] gap-x-4">
          <span className="font-mono">file store</span>
          <span className="text-right tabular-nums">{formatInt(project.files)} files</span>
          <span className="w-20 text-right tabular-nums">{formatBytes(project.file_bytes)}</span>
        </div>
        {project.last_job?.message ? (
          <p className="text-muted-foreground mt-2 line-clamp-3" title={project.last_job.message}>
            Last {project.last_job.kind}: {project.last_job.message}
          </p>
        ) : null}
      </div>
    </div>
  );
}

function DeleteDialog({ project, onClose }: { project: ProjectStorage | null; onClose: () => void }) {
  const [typed, setTyped] = useState("");
  const remove = useAdminDeleteProject();
  const open = project !== null;

  function close() {
    setTyped("");
    onClose();
  }

  function confirm() {
    if (!project) return;
    remove.mutate(project.id, {
      onSuccess: (result) => {
        const files =
          result.kept_files > 0
            ? `${formatInt(result.kept_files)} unused files stay until the next clean-up, because another project is importing.`
            : `Freed ${formatBytes(result.freed_bytes)} in ${formatInt(result.removed_files)} files.`;
        toast.success(`Deleted ${project.name}`, { description: files });
        close();
      },
    });
  }

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? null : close())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete {project?.name}?</DialogTitle>
          <DialogDescription>
            This removes the project with its {formatInt(project?.revisions)} revisions, {formatInt(project?.commits)}{" "}
            history commits, layers, numbers, receipts and 3D city, about {formatBytes(project?.total_bytes)}. Stored
            files that no other project uses are removed too. It cannot be undone. The PangeAI call log keeps its
            calls.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-2">
          <Label htmlFor="confirm-project-id">
            Type <span className="font-mono">{project?.id}</span> to confirm
          </Label>
          <Input
            id="confirm-project-id"
            autoComplete="off"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && typed === project?.id) confirm();
            }}
          />
        </div>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Cancel</Button>
          </DialogClose>
          <Button variant="destructive" disabled={typed !== project?.id || remove.isPending} onClick={confirm}>
            {remove.isPending ? <Loader2 className="animate-spin" /> : <Trash2 />} Delete project
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ProjectStorageTable({ projects }: { projects: ProjectStorage[] }) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<ProjectStorage | null>(null);
  const reimport = useAdminStartImport();
  const largest = [...projects].sort((a, b) => b.total_bytes - a.total_bytes);

  return (
    <>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-8" />
            <TableHead>Project</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Revisions</TableHead>
            <TableHead className="min-w-40">Storage</TableHead>
            <TableHead>Last job</TableHead>
            <TableHead className="text-right">Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {largest.map((project) => {
            const open = expanded === project.id;
            const busy = isBusy(project.status);
            const canImport = !busy && project.status !== "new" && project.status !== "not_found";
            return (
              <Fragment key={project.id}>
                <TableRow data-state={open ? "selected" : undefined}>
                  <TableCell>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="size-7"
                      aria-expanded={open}
                      aria-label={open ? `Hide details of ${project.name}` : `Show details of ${project.name}`}
                      onClick={() => setExpanded(open ? null : project.id)}
                    >
                      <ChevronRight className={cn("transition-transform", open && "rotate-90")} />
                    </Button>
                  </TableCell>
                  <TableCell>
                    <div className="font-medium">{project.name}</div>
                    <div className="text-muted-foreground font-mono text-xs">{project.id}</div>
                  </TableCell>
                  <TableCell>
                    <StatusBadge status={project.status} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInt(project.revisions)}
                    <div className="text-muted-foreground text-xs">{formatInt(project.commits)} commits</div>
                  </TableCell>
                  <TableCell>
                    <div className="grid gap-1.5">
                      <span className="font-mono text-sm tabular-nums">{formatBytes(project.total_bytes)}</span>
                      <SizeBar project={project} />
                    </div>
                  </TableCell>
                  <TableCell className="text-xs">
                    {project.last_job ? (
                      <>
                        <div className="first-letter:uppercase">
                          {project.last_job.kind} {project.last_job.state}
                        </div>
                        <div className="text-muted-foreground">{formatTime(project.last_job.updated_at)}</div>
                      </>
                    ) : (
                      <span className="text-muted-foreground">none</span>
                    )}
                  </TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-1">
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button asChild variant="ghost" size="icon" className="size-8">
                            <Link to={`/projects/${encodeURIComponent(project.id)}`} aria-label={`Open ${project.name}`}>
                              <ExternalLink />
                            </Link>
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Open in the viewer</TooltipContent>
                      </Tooltip>
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-8"
                            disabled={!canImport || reimport.isPending}
                            aria-label={`Import ${project.name} again`}
                            onClick={() =>
                              reimport.mutate(project.id, {
                                onSuccess: () => toast.success(`Import of ${project.name} started`),
                              })
                            }
                          >
                            <RefreshCw className={cn(project.status === "importing" && "animate-spin")} />
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Import again into a new revision (makes PangeAI calls)</TooltipContent>
                      </Tooltip>
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="text-destructive hover:text-destructive size-8"
                            disabled={busy}
                            aria-label={`Delete ${project.name}`}
                            onClick={() => setDeleting(project)}
                          >
                            <Trash2 />
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>{busy ? "Wait until the job is done" : "Delete project"}</TooltipContent>
                      </Tooltip>
                    </div>
                  </TableCell>
                </TableRow>
                {open ? (
                  <TableRow className="hover:bg-transparent">
                    <TableCell />
                    <TableCell colSpan={6} className="whitespace-normal">
                      <Details project={project} />
                    </TableCell>
                  </TableRow>
                ) : null}
              </Fragment>
            );
          })}
        </TableBody>
      </Table>
      <DeleteDialog project={deleting} onClose={() => setDeleting(null)} />
    </>
  );
}
