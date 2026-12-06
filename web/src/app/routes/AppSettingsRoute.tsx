import { Loader2, Lock, Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Alert, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { ApiError } from "../api/client";
import { useAdminCleanup, useAdminOverview, useProjects, useServerStatus } from "../api/hooks";
import type { AdminOverview } from "../api/types";
import { formatBytes, formatInt } from "../lib/format";
import { LlmSettingsSection } from "./settings/LlmSettingsSection";
import { ProjectStorageTable } from "./settings/ProjectStorageTable";

function CleanupButton({ data }: { data: AdminOverview }) {
  const [open, setOpen] = useState(false);
  const cleanup = useAdminCleanup();
  return (
    <>
      <Button variant="outline" size="sm" disabled={data.store.unused_files === 0} onClick={() => setOpen(true)}>
        <Sparkles /> Clean up unused files
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove unused files?</DialogTitle>
            <DialogDescription>
              {formatInt(data.store.unused_files)} stored files ({formatBytes(data.store.unused_bytes)}) belong to no
              revision, history entry or receipt, for example after a deleted project. Files stored in the last six hours
              stay, because an import may still be writing the rows that name them.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline">Cancel</Button>
            </DialogClose>
            <Button
              disabled={cleanup.isPending}
              onClick={() =>
                cleanup.mutate(undefined, {
                  onSuccess: (result) => {
                    toast.success(`Removed ${formatInt(result.removed_files)} files`, {
                      description: `Freed ${formatBytes(result.freed_bytes)}. ${formatInt(result.kept_files)} recent files kept.`,
                    });
                    setOpen(false);
                  },
                })
              }
            >
              {cleanup.isPending ? <Loader2 className="animate-spin" /> : <Sparkles />} Remove files
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function LoadError({ label, retry }: { label: string; retry: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      <span role="status">Could not load {label}.</span>
      <Button size="sm" variant="outline" onClick={retry}>Retry</Button>
    </div>
  );
}

export function AppSettingsRoute() {
  const projects = useProjects();
  const server = useServerStatus();
  const [showStorage, setShowStorage] = useState(false);
  const restricted = server.error instanceof ApiError && server.error.status === 403;
  const overview = useAdminOverview(showStorage && Boolean(server.data) && !restricted);
  const status = server.data;
  const storage = overview.data;
  const jobs = status?.queue.jobs;

  return (
    <section className="mx-auto grid max-w-4xl gap-8" aria-labelledby="settings-heading">
      <h1 id="settings-heading" className="text-2xl font-semibold tracking-tight">Project administration</h1>
      {restricted ? (
        <Alert>
          <Lock />
          <AlertTitle>Open the app through the team’s Tailscale connection to manage projects.</AlertTitle>
        </Alert>
      ) : null}

      <section className="grid gap-3" aria-labelledby="admin-projects">
        <h2 id="admin-projects" className="text-base font-semibold">Projects</h2>
        {projects.data?.projects.length ? (
          <div className="rounded-lg border">
            <ProjectStorageTable projects={projects.data.projects} storage={storage?.projects}
              canManage={Boolean(status) && !restricted} />
          </div>
        ) : projects.isPending ? <p role="status" className="text-sm">Loading projects…</p>
          : projects.isError ? <LoadError label="projects" retry={() => void projects.refetch()} />
          : <p className="text-muted-foreground text-sm">No projects.</p>}
      </section>

      {!restricted && (
        <>
          <section className="grid gap-3 border-t pt-5" aria-labelledby="admin-server">
            <h2 id="admin-server" className="text-base font-semibold">Server status</h2>
            {server.isPending ? <p role="status" className="text-sm">Loading server status…</p>
              : server.isError ? <LoadError label="server status" retry={() => void server.refetch()} />
              : status && (
                <p className="text-muted-foreground flex flex-wrap gap-x-5 gap-y-1 text-sm">
                  <span>{status.queue.workers_alive == null ? "Worker status unavailable"
                    : status.queue.workers_alive > 0 ? "Worker running" : "No worker heartbeat"}</span>
                  {status.queue.available && <span>{formatInt(jobs?.doing ?? 0)} running · {formatInt(jobs?.todo ?? 0)} queued · {formatInt(jobs?.failed ?? 0)} failed</span>}
                  <span>{status.disk ? `${formatBytes(status.disk.free)} disk space free` : "Disk space unavailable"}</span>
                </p>
              )}
          </section>

          <LlmSettingsSection enabled={Boolean(status)} />

          <section className="grid gap-3 border-t pt-5" aria-labelledby="admin-maintenance">
            <h2 id="admin-maintenance" className="text-base font-semibold">Maintenance</h2>
            {status && (
              <details onToggle={(event) => setShowStorage(event.currentTarget.open)}>
                <summary className="w-fit cursor-pointer text-sm font-medium">Storage details</summary>
                <div className="mt-3 grid gap-3">
                  {overview.isFetching ? <p role="status" className="text-sm">Measuring project storage and unused files. This can take about 30 seconds.</p> : null}
                  {overview.isError && <LoadError label="storage details" retry={() => void overview.refetch()} />}
                  {storage && (
                    <>
                      <p className="text-muted-foreground text-sm">
                        {formatBytes(storage.database.bytes)} database · {formatBytes(storage.store.bytes)} file store
                      </p>
                      <details>
                        <summary className="w-fit cursor-pointer text-sm">Largest database tables</summary>
                        <ul className="mt-2 grid max-w-sm gap-1 text-sm">
                          {storage.database.tables.map((table) => (
                            <li key={table.name} className="flex justify-between gap-4">
                              <span className="break-all">{table.name}</span>
                              <span className="shrink-0 tabular-nums">{formatBytes(table.bytes)}</span>
                            </li>
                          ))}
                        </ul>
                      </details>
                      <div className="flex flex-wrap items-center gap-3">
                        <CleanupButton data={storage} />
                        <span className="text-muted-foreground text-sm">
                          {formatBytes(storage.store.unused_bytes)} in unused files
                        </span>
                        <Button variant="ghost" size="sm" disabled={overview.isFetching}
                          onClick={() => void overview.refetch()}>Refresh storage</Button>
                      </div>
                    </>
                  )}
                </div>
              </details>
            )}
          </section>
        </>
      )}
    </section>
  );
}
