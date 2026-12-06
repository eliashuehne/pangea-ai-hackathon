import { Building2 } from "lucide-react";
import { Link, NavLink, Outlet } from "react-router";
import { cn } from "@/lib/utils";
import { GIT_SHA, GIT_SHORT_SHA } from "@/lib/buildInfo";

const LINK = "rounded-md px-2.5 py-1.5 text-sm transition-colors";

export function Layout() {
  return (
    <div className="flex min-h-svh flex-col">
      <header className="bg-background/80 supports-[backdrop-filter]:bg-background/60 sticky top-0 z-40 border-b backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-2 px-5 sm:px-8">
          <Link
            to="/"
            className="focus-visible:ring-ring/50 flex items-center gap-2.5 rounded-md font-semibold tracking-tight whitespace-nowrap outline-none focus-visible:ring-[3px]"
          >
            <span className="bg-primary text-primary-foreground flex size-7 items-center justify-center rounded-lg">
              <Building2 className="size-4" aria-hidden />
            </span>
            Digital Twin
          </Link>
          <nav className="ml-auto flex items-center gap-1">
            <NavLink
              to="/"
              end
              className={({ isActive }) =>
                cn(LINK, isActive ? "text-foreground bg-secondary" : "text-muted-foreground hover:text-foreground")
              }
            >
              Projects
            </NavLink>
            <NavLink
              to="/new"
              className={({ isActive }) =>
                cn(LINK, isActive ? "text-foreground bg-secondary" : "text-muted-foreground hover:text-foreground")
              }
            >
              New city
            </NavLink>
          </nav>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-5 py-10 sm:px-8 sm:py-14">
        <Outlet />
      </main>
      <footer className="border-t">
        <div className="text-muted-foreground mx-auto flex max-w-6xl flex-wrap items-center gap-x-2.5 gap-y-1 px-5 py-5 font-mono text-[11px] sm:px-8">
          <span>PangeAI toolkit</span>
          <span aria-hidden>·</span>
          <span>OpenStreetMap ODbL</span>
          <span aria-hidden>·</span>
          <span>PNOA CC BY 4.0 scne.es</span>
          <span aria-hidden>·</span>
          <span>Catastro</span>
          <span className="ml-auto" title={`Deployed commit ${GIT_SHA}`}>
            {GIT_SHORT_SHA}
          </span>
        </div>
      </footer>
    </div>
  );
}
