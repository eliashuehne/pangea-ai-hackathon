import { Building2 } from "lucide-react";
import { Link, Outlet } from "react-router";

export function Layout() {
  return (
    <div className="min-h-svh">
      <header className="border-b">
        <div className="mx-auto flex h-14 max-w-5xl items-center gap-3 px-6">
          <Link to="/" className="flex items-center gap-2 font-semibold tracking-tight whitespace-nowrap">
            <Building2 className="size-5 text-sky-400" aria-hidden />
            Digital Twin
          </Link>
          <span className="text-muted-foreground hidden text-sm sm:inline">City projects with PangeAI receipts</span>
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-6 py-8">
        <Outlet />
      </main>
    </div>
  );
}
