import { Building2, Settings } from "lucide-react";
import { Link, NavLink, Outlet } from "react-router";
import { GIT_SHA, GIT_SHORT_SHA } from "@/lib/buildInfo";

export function Layout() {
  return (
    <div className="flex min-h-svh flex-col">
      <header className="pointer-events-none fixed inset-x-0 top-3 z-40 flex justify-center px-4 sm:top-4">
        <div className="material pointer-events-auto flex h-12 w-full max-w-5xl items-center gap-3 rounded-full pr-4 pl-2">
          <Link
            to="/"
            className="focus-visible:ring-ring/50 flex items-center gap-2.5 rounded-full py-1 pr-2 pl-1 font-medium tracking-tight whitespace-nowrap outline-none focus-visible:ring-[3px]"
          >
            <span className="bg-primary text-primary-foreground flex size-8 items-center justify-center rounded-full">
              <Building2 className="size-4" aria-hidden />
            </span>
            savethecity
          </Link>
          <span className="bg-border hidden h-4 w-px sm:block" aria-hidden />
          <span className="text-muted-foreground hidden text-sm sm:inline">City projects with PangeAI receipts</span>
          <span
            className="text-muted-foreground/70 ml-auto font-mono text-xs"
            title={`Deployed commit ${GIT_SHA}`}
          >
            {GIT_SHORT_SHA}
          </span>
          <NavLink
            to="/settings"
            aria-label="Settings"
            title="Settings: storage and projects"
            className="text-muted-foreground hover:text-foreground aria-[current=page]:text-foreground focus-visible:ring-ring/50 -mr-2 flex size-8 items-center justify-center rounded-full outline-none focus-visible:ring-[3px]"
          >
            <Settings className="size-4" aria-hidden />
          </NavLink>
        </div>
      </header>
      <main className="mx-auto w-full max-w-5xl flex-1 px-6 pt-24 pb-10">
        <Outlet />
      </main>
    </div>
  );
}
