import { AlertCircle, Cpu, Database, HardDrive, Loader2, Lock, Package, RefreshCw, Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "../api/client";
import { useAdminCleanup, useAdminOverview } from "../api/hooks";
import type { AdminOverview } from "../api/types";
import { formatBytes, formatInt, formatTime } from "../lib/format";
import { ProjectStorageTable } from "./settings/ProjectStorageTable";

function Stat({
  icon: Icon,
  title,
  value,
  children,
}: {
  icon: typeof Database;
  title: string;
  value: string;
  children?: React.ReactNode;
}) {
  return (
    <Card className="gap-2 py-4">
      <CardHeader className="px-4">
        <CardDescription className="flex items-center gap-2 text-xs">
          <Icon className="size-3.5" aria-hidden /> {title}
        </CardDescription>
        <CardTitle className="font-mono text-xl tabular-nums">{value}</CardTitle>
      </CardHeader>
      {children ? <CardContent className="text-muted-foreground grid gap-1.5 px-4 text-xs">{children}</CardContent> : null}
    </Card>
  );
}

function ServerCards({ data }: { data: AdminOverview }) {
  const { database, store, queue } = data;
  const disk = store.disk;
  const queued = queue.jobs.todo ?? 0;
  const running = queue.jobs.doing ?? 0;
  const failed = queue.jobs.failed ?? 0;
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Stat icon={Database} title="Database" value={formatBytes(database.bytes)}>
        Largest table: {database.tables[0] ? `${database.tables[0].name}, ${formatBytes(database.tables[0].bytes)}` : "none"}
      </Stat>
      <Stat icon={Package} title="File store" value={formatBytes(store.bytes)}>
        <span>{formatInt(store.files)} files</span>
        <span className={store.unused_files ? "text-warning" : undefined}>
          {formatInt(store.unused_files)} unused, {formatBytes(store.unused_bytes)}
        </span>
      </Stat>
      <Stat icon={HardDrive} title="Server disk" value={disk ? `${formatBytes(disk.free)} free` : "n/a"}>
        {disk ? (
          <>
            <Progress value={(disk.used / disk.total) * 100} aria-label="Disk used" />
            <span>
              {formatBytes(disk.used)} of {formatBytes(disk.total)} used
            </span>
          </>
        ) : null}
      </Stat>
      <Stat
        icon={Cpu}
        title="Worker"
        value={queue.workers_alive == null ? "n/a" : queue.workers_alive > 0 ? "Running" : "No heartbeat"}
      >
        <span>
          {formatInt(running)} running, {formatInt(queued)} queued, {formatInt(failed)} failed jobs
        </span>
        <span>Last PangeAI call: {data.last_pangeai_call ? formatTime(data.last_pangeai_call) : "none"}</span>
      </Stat>
    </div>
  );
}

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

export function AppSettingsRoute() {
  const overview = useAdminOverview();
  const data = overview.data;
  const total = data?.projects.reduce((sum, p) => sum + p.total_bytes, 0) ?? 0;

  return (
    <section className="grid gap-6" aria-labelledby="settings-heading">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="settings-heading" className="text-2xl font-semibold tracking-tight">
            Settings
          </h1>
          <p className="text-muted-foreground text-sm">
            Storage per project, project deletion and the state of the server.
            {data?.login ? ` Signed in on the tailnet as ${data.login}.` : null}
          </p>
        </div>
        <Button variant="ghost" size="sm" disabled={overview.isFetching} onClick={() => void overview.refetch()}>
          <RefreshCw className={overview.isFetching ? "animate-spin" : undefined} /> Refresh
        </Button>
      </div>

      {overview.isPending ? (
        <div className="grid gap-4" role="status" aria-label="Loading settings">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[0, 1, 2, 3].map((index) => (
              <Skeleton key={index} className="h-28 rounded-xl" />
            ))}
          </div>
          <Skeleton className="h-64 rounded-xl" />
        </div>
      ) : overview.isError ? (
        overview.error instanceof ApiError && overview.error.status === 403 ? (
          <Alert>
            <Lock />
            <AlertTitle>Settings are open to the team only</AlertTitle>
            <AlertDescription>
              This address is the public link. Open the app on the team address in the tailnet to see storage and delete
              projects.
            </AlertDescription>
          </Alert>
        ) : (
          <Alert variant="destructive">
            <AlertCircle />
            <AlertTitle>Could not load settings</AlertTitle>
            <AlertDescription>
              <p>{overview.error.message}</p>
              <Button variant="outline" size="sm" onClick={() => void overview.refetch()}>
                Retry
              </Button>
            </AlertDescription>
          </Alert>
        )
      ) : data ? (
        <>
          <ServerCards data={data} />
          <Card className="gap-4">
            <CardHeader className="flex flex-wrap items-start justify-between gap-3">
              <div className="grid gap-1">
                <CardTitle>Projects</CardTitle>
                <CardDescription>
                  {formatInt(data.projects.length)} projects use {formatBytes(total)}: database rows plus stored files.
                  Open a row for the size of each table.
                </CardDescription>
              </div>
              <CleanupButton data={data} />
            </CardHeader>
            <CardContent>
              {data.projects.length ? (
                <ProjectStorageTable projects={data.projects} />
              ) : (
                <p className="text-muted-foreground text-sm">No projects.</p>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </section>
  );
}
