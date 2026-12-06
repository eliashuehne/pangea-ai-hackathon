import { ArrowLeft, Loader2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useCreateProject } from "../api/hooks";
import type { PlaceSuggestion } from "../api/types";
import { CityPicker } from "../components/CityPicker";

export function NewProjectRoute() {
  const navigate = useNavigate();
  const create = useCreateProject();
  const [city, setCity] = useState<PlaceSuggestion | null>(null);

  function onSubmit() {
    if (!city) return;
    create.mutate(
      {
        name: city.name,
        city: { name: city.name, country: city.country_code, admin_level: null },
        auto_import: true,
      },
      { onSuccess: (project) => navigate(`/projects/${encodeURIComponent(project.id)}`) },
    );
  }

  return (
    <div className="mx-auto grid max-w-2xl gap-6">
      <Button asChild variant="ghost" size="sm" className="justify-self-start">
        <Link to="/">
          <ArrowLeft /> Projects
        </Link>
      </Button>
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">New project</CardTitle>
          <CardDescription>
            Search for a city with at least 100,000 residents. The 3D viewer opens when the city is
            ready.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              onSubmit();
            }}
            className="grid gap-6"
            noValidate
          >
            <CityPicker value={city} onChange={setCity} autoFocus />
            <div className="flex justify-end gap-2">
              <Button asChild variant="outline">
                <Link to="/">Cancel</Link>
              </Button>
              <Button type="submit" disabled={!city || create.isPending}>
                {create.isPending ? <Loader2 className="animate-spin" /> : null}
                Create project
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
