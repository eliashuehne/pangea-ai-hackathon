import { AlertCircle, FolderPlus, Plus } from "lucide-react";
import { Link } from "react-router";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useProjects } from "../api/hooks";
import { StatusBadge } from "../components/StatusBadge";

export function ProjectsRoute() {
  const projects = useProjects();

  return (
    <section className="grid gap-6" aria-labelledby="projects-heading">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 id="projects-heading" className="text-2xl font-semibold tracking-tight">
            Projects
          </h1>
          <p className="text-muted-foreground text-sm">Each project is one city with its own data import.</p>
        </div>
        <Button asChild>
          <Link to="/new">
            <Plus /> New project
          </Link>
        </Button>
      </div>

      {projects.isPending ? (
        <div className="grid gap-4 sm:grid-cols-2" role="status" aria-label="Loading projects">
          {[0, 1, 2, 3].map((index) => (
            <Skeleton key={index} className="h-28 rounded-[20px]" />
          ))}
        </div>
      ) : projects.isError ? (
        <Alert variant="destructive">
          <AlertCircle />
          <AlertTitle>Could not load projects</AlertTitle>
          <AlertDescription>
            <p>{projects.error.message}</p>
            <Button variant="outline" size="sm" onClick={() => void projects.refetch()}>
              Retry
            </Button>
          </AlertDescription>
        </Alert>
      ) : projects.data.projects.length === 0 ? (
        <Card className="items-center py-12 text-center">
          <FolderPlus className="text-muted-foreground size-10" aria-hidden />
          <CardHeader className="w-full justify-items-center">
            <CardTitle>No projects yet</CardTitle>
            <CardDescription>Create a project to find a city and import its data.</CardDescription>
          </CardHeader>
          <Button asChild>
            <Link to="/new">
              <Plus /> New project
            </Link>
          </Button>
        </Card>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2" role="list">
          {projects.data.projects.map((project) => (
            <li key={project.id}>
              <Link
                to={`/projects/${encodeURIComponent(project.id)}`}
                className="block rounded-[20px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <Card className="h-full gap-3 transition-[transform,box-shadow] duration-200 ease-(--ease-o2) hover:-translate-y-0.5 hover:shadow-[0_2px_4px_rgba(15,23,42,0.07),0_14px_38px_rgba(15,23,42,0.2),0_0_0_0.5px_rgba(0,0,0,0.08)]">
                  <CardHeader>
                    <CardTitle className="text-base">{project.name}</CardTitle>
                    <CardDescription className="font-mono text-xs">{project.id}</CardDescription>
                  </CardHeader>
                  <div className="flex flex-wrap items-center gap-2 px-6">
                    <StatusBadge status={project.status} />
                    {project.revision != null ? (
                      <Badge variant="secondary">Revision {project.revision}</Badge>
                    ) : null}
                    {project.boundary_ref ? (
                      <span className="text-muted-foreground font-mono text-xs">boundary {project.boundary_ref}</span>
                    ) : null}
                  </div>
                </Card>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
