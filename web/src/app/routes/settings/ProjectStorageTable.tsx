import { ChevronRight, Loader2, MoreHorizontal, Trash2 } from "lucide-react";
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
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { isBusy, useAdminDeleteProject, useAdminStartImport } from "../../api/hooks";
import type { ProjectStorage, ProjectSummary, StorageGroup } from "../../api/types";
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

function DeleteDialog({ project, onClose }: { project: ProjectSummary | null; onClose: () => void }) {
  const [typed, setTyped] = useState("");
  const remove = useAdminDeleteProject();
  const open = project !== null;

  function close() {
    setTyped("");
    onClose();
  }

  function confirm() {
    if (!project || remove.isPending) return;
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
            This permanently removes the project and its revisions, history, layers, receipts and 3D city.
            Files used by other projects and the PangeAI call log are retained.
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

export function ProjectStorageTable({
  projects,
  storage,
  canManage,
}: {
  projects: ProjectSummary[];
  storage: ProjectStorage[] | undefined;
  canManage: boolean;
}) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [actions, setActions] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);
  const reimport = useAdminStartImport();

  return (
    <>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Project</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Last import</TableHead>
            <TableHead>Storage</TableHead>
            {canManage && <TableHead className="text-right">Actions</TableHead>}
          </TableRow>
        </TableHeader>
        <TableBody>
          {projects.map((project) => {
            const usage = storage?.find((entry) => entry.id === project.id);
            const open = expanded === project.id;
            const busy = isBusy(project.status);
            const canImport = !busy && project.status !== "new" && project.status !== "not_found";
            const lastJob = project.job?.kind === "import" ? project.job : null;
            return (
              <Fragment key={project.id}>
                <TableRow>
                  <TableCell>
                    <Link className="font-medium hover:underline" to={`/projects/${encodeURIComponent(project.id)}`}>
                      {project.name}
                    </Link>
                  </TableCell>
                  <TableCell><StatusBadge status={project.status} /></TableCell>
                  <TableCell className="capitalize">{lastJob?.state ?? "—"}</TableCell>
                  <TableCell>
                    {usage ? (
                      <div className="grid gap-1">
                        <Button variant="ghost" size="sm" className="w-fit px-1" aria-expanded={open}
                          aria-label={`${project.name} storage details, ${formatBytes(usage.total_bytes)}`}
                          onClick={() => setExpanded(open ? null : project.id)}>
                          <ChevronRight className={cn(open && "rotate-90")} /> {formatBytes(usage.total_bytes)}
                        </Button>
                        <SizeBar project={usage} />
                      </div>
                    ) : "—"}
                  </TableCell>
                  {canManage && (
                    <TableCell className="text-right">
                      <Popover open={actions === project.id} onOpenChange={(next) => setActions(next ? project.id : null)}>
                        <PopoverTrigger asChild>
                          <Button variant="ghost" size="icon" aria-label={`Actions for ${project.name}`}>
                            <MoreHorizontal />
                          </Button>
                        </PopoverTrigger>
                        <PopoverContent align="end" className="grid w-44 gap-1 p-1">
                          <Button variant="ghost" className="justify-start" disabled={!canImport || reimport.isPending}
                            onClick={() => {
                              setActions(null);
                              reimport.mutate(project.id, {
                                onSuccess: () => toast.success(`Import of ${project.name} started`),
                              });
                            }}>
                            Re-import
                          </Button>
                          <Button variant="ghost" className="text-destructive justify-start" disabled={busy}
                            onClick={() => { setActions(null); setDeleting(project); }}>
                            Delete project
                          </Button>
                        </PopoverContent>
                      </Popover>
                    </TableCell>
                  )}
                </TableRow>
                {open && usage && (
                  <TableRow>
                    <TableCell colSpan={canManage ? 5 : 4} className="whitespace-normal">
                      <Details project={usage} />
                    </TableCell>
                  </TableRow>
                )}
              </Fragment>
            );
          })}
        </TableBody>
      </Table>
      <DeleteDialog project={deleting} onClose={() => setDeleting(null)} />
    </>
  );
}
