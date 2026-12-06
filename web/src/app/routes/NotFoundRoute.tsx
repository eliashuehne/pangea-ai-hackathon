import { Link } from "react-router";
import { Button } from "@/components/ui/button";

export function NotFoundRoute() {
  return (
    <div className="grid justify-items-start gap-4">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="text-muted-foreground">This address does not match a page of the app.</p>
      <Button asChild variant="outline">
        <Link to="/">Back to projects</Link>
      </Button>
    </div>
  );
}
