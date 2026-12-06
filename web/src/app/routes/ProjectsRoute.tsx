import { AlertCircle, Plus } from "lucide-react";
import { Link } from "react-router";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useProjects } from "../api/hooks";
import { ProjectCard } from "../components/ProjectCard";

// The home page: every city project as a card with its 3D preview.
export function ProjectsRoute() {
  const projects = useProjects();
  const list = projects.data?.projects ?? [];

  return (
    <section className="grid gap-8" aria-labelledby="projects-heading">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="grid gap-1.5">
          <h1 id="projects-heading" className="text-3xl font-semibold tracking-tight sm:text-4xl">
            Cities
          </h1>
          <p className="text-muted-foreground max-w-xl text-[15px]">
            Each project imports one city from the PangeAI toolkit and opens it as a 3D twin.
          </p>
        </div>
        <Button asChild size="lg" className="rounded-full px-5">
          <Link to="/new">
            <Plus /> New project
          </Link>
        </Button>
      </div>

      {projects.isPending ? (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3" role="status" aria-label="Loading projects">
          {[0, 1, 2].map((index) => (
            <Skeleton key={index} className="aspect-[4/4] rounded-[20px]" />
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
      ) : (
        <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3" role="list">
          {list.map((project) => (
            <li key={project.id}>
              <ProjectCard project={project} />
            </li>
          ))}
          <li>
            <Link
              to="/new"
              className="group text-muted-foreground hover:text-foreground hover:border-foreground/25 focus-visible:ring-ring/60 flex h-full min-h-64 flex-col items-center justify-center gap-3 rounded-[20px] border-2 border-dashed p-6 text-center transition-colors outline-none focus-visible:ring-[3px]"
            >
              <span className="bg-muted group-hover:bg-primary group-hover:text-primary-foreground flex size-11 items-center justify-center rounded-full transition-colors">
                <Plus className="size-5" aria-hidden />
              </span>
              <span className="text-sm font-medium">{list.length ? "Add a city" : "Add your first city"}</span>
              <span className="max-w-56 text-xs">Search a city by name; the worker finds its boundary and imports its data.</span>
            </Link>
          </li>
        </ul>
      )}
    </section>
  );
}
