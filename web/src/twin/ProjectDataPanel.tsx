import { useMemo } from "react";
import { useSearchParams } from "react-router";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AlertCircle } from "lucide-react";
import { ApiError } from "../app/api/client";
import { useProject, useProjectInvalidation, useReceipts } from "../app/api/hooks";
import { StatusBadge } from "../app/components/StatusBadge";
import { StatusPanel } from "../app/routes/ProjectRoute";
import { CheckSection } from "../app/routes/project/CheckSection";
import { CitySection } from "../app/routes/project/CitySection";
import { DataSources } from "../app/routes/project/DataSources";
import { ImportHistory } from "../app/routes/project/ImportHistory";
import { LayersSection } from "../app/routes/project/LayersSection";
import { ReceiptsSection } from "../app/routes/project/ReceiptsSection";
import { SidePanel } from "./SidePanel";

// The project data drawer of the 3D viewer. Its open state lives in the URL
// (?panel=data) so links to /projects/:id?panel=data open it directly.
export function ProjectDataPanel({ project }: { project: string }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const open = searchParams.get("panel") === "data";

  const detail = useProject(project);
  const receipts = useReceipts(project, detail.isSuccess && open);
  useProjectInvalidation(project, detail.data?.status, detail.data?.revision);

  const receiptMap = useMemo(
    () => new Map((receipts.data?.receipts ?? []).map((receipt) => [receipt.call_id, receipt])),
    [receipts.data],
  );

  const onOpenChange = (next: boolean) => {
    if (next) return; // opened through the URL only
    const params = new URLSearchParams(searchParams);
    params.delete("panel");
    setSearchParams(params, { replace: true });
  };

  const data = detail.data;

  return (
    <SidePanel open={open} onOpenChange={onOpenChange} title="Project data" widthClassName="max-w-xl">
      {detail.isPending ? (
        <div className="grid gap-4" role="status" aria-label="Loading project data">
          <Skeleton className="h-6 w-40" />
          <Skeleton className="h-9" />
          <Skeleton className="h-40" />
        </div>
      ) : detail.isError ? (
        <Alert variant="destructive">
          <AlertCircle />
          <AlertTitle>
            {detail.error instanceof ApiError && detail.error.status === 404
              ? "Unknown project"
              : "Could not load the project"}
          </AlertTitle>
          <AlertDescription>{detail.error.message}</AlertDescription>
        </Alert>
      ) : data ? (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <StatusBadge status={data.status} />
            {data.revision != null ? <Badge variant="secondary">Revision {data.revision}</Badge> : null}
            <span className="text-muted-foreground font-mono text-xs">{data.id}</span>
          </div>
          <Tabs defaultValue="overview">
            <TabsList variant="line" className="w-full">
              <TabsTrigger value="overview">Overview</TabsTrigger>
              <TabsTrigger value="sources">Sources</TabsTrigger>
              <TabsTrigger value="imports">Imports</TabsTrigger>
              <TabsTrigger value="receipts">Receipts</TabsTrigger>
            </TabsList>
            <TabsContent value="overview" className="grid gap-6 pt-4">
              <StatusPanel project={data} />
              {data.place ? <CitySection place={data.place} receipts={receiptMap} /> : null}
              {data.check ? <CheckSection check={data.check} receipts={receiptMap} /> : null}
            </TabsContent>
            <TabsContent value="sources" className="grid gap-6 pt-4">
              <DataSources project={data} />
              <LayersSection project={data} receipts={receiptMap} />
            </TabsContent>
            <TabsContent value="imports" className="pt-4">
              <ImportHistory project={data} />
            </TabsContent>
            <TabsContent value="receipts" className="pt-4">
              {receipts.isError ? <p role="alert">Could not load receipts.</p> : (
                <ReceiptsSection receipts={receipts.data?.receipts ?? []} loading={receipts.isPending} />
              )}
            </TabsContent>
          </Tabs>
        </>
      ) : null}
    </SidePanel>
  );
}
