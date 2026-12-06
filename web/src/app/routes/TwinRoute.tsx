import { ArrowLeft, Box } from "lucide-react";
import { Link, useParams } from "react-router";
import { Button } from "@/components/ui/button";

// Full-screen route without the app shell. The 3D twin (web/src/twin/Twin.tsx) comes with PR #46.
export function TwinRoute() {
  const { id = "" } = useParams();
  // After #46 merges: return <Twin project={id} />;
  return (
    <div className="fixed inset-0 flex items-center justify-center bg-neutral-950">
      <Button asChild variant="outline" size="sm" className="absolute top-4 left-4">
        <Link to={`/projects/${encodeURIComponent(id)}`}>
          <ArrowLeft /> Back to project
        </Link>
      </Button>
      <div className="grid justify-items-center gap-3 text-center">
        <Box className="text-muted-foreground size-10" aria-hidden />
        <p className="text-lg font-medium">3D twin arrives with PR #46</p>
        <p className="text-muted-foreground text-sm">Project {id}</p>
      </div>
    </div>
  );
}
