import { ArrowLeft, Database, Film, RotateCcw, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ViewOptions } from "@/twin/ViewOptions";
import {
  applyQualityPreset,
  defaultViewPreferences,
  readViewPreferences,
  saveViewPreferences,
  type ViewPreferences,
} from "@/twin/viewPreferences";
import { useProject } from "../api/hooks";

export function SettingsRoute() {
  const { id = "" } = useParams();
  const project = useProject(id);
  const [view, setView] = useState<ViewPreferences>(() => readViewPreferences(id));

  function handleChange(next: ViewPreferences) {
    setView(next);
    saveViewPreferences(id, next);
  }

  const deviceDpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
  const effectiveDpr = Math.min(deviceDpr, view.resolutionScale);
  const title = project.data?.name ? `${project.data.name} rendering settings` : "Rendering settings";

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Button asChild variant="ghost" size="sm">
            <Link to={`/projects/${encodeURIComponent(id)}`}>
              <ArrowLeft /> Back to 3D viewer
            </Link>
          </Button>
          <Button asChild variant="ghost" size="sm">
            <Link to={`/projects/${encodeURIComponent(id)}?panel=data`}>
              <Database /> Data overview
            </Link>
          </Button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => handleChange(applyQualityPreset(view, "cinematic"))}
          >
            <Film /> Set Cinematic for video
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() =>
              handleChange({ ...defaultViewPreferences(), time: view.time, model: view.model, trackpadOrbit: view.trackpadOrbit })
            }
          >
            <RotateCcw /> Reset to Balanced
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <Badge variant={view.preset === "cinematic" ? "default" : "secondary"} className="capitalize">
          {view.preset}
        </Badge>
        <span className="text-muted-foreground font-mono text-xs">
          Display DPR {deviceDpr.toFixed(2)} · Render cap {effectiveDpr.toFixed(2)}x
        </span>
      </div>

      <ViewOptions value={view} onChange={handleChange} layout="page" />

      <div className="grid gap-4 md:grid-cols-2">
        <Card className="gap-2 p-5">
          <CardHeader className="p-0">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Sparkles className="size-4" /> Always-on smart optimizations
            </CardTitle>
            <CardDescription className="text-xs leading-relaxed">
              Every preset uses frustum-aware agent spawning (cars and pedestrians recycle into the visible viewport and scale off at city-wide altitude), tile frustum culling for buildings, roads, and trees, opaque early-Z sea rendering, batched district outlines, and lazy wet-cell-only flood meshes. Aerial orthophotos map onto both ground and 3D building roofs; set{" "}
              <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">VITE_CESIUM_ION_TOKEN</code> in{" "}
              <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">.env</code> or{" "}
              <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">web/.env</code> to also unlock Google Photorealistic 3D Tiles ({import.meta.env.VITE_CESIUM_ION_TOKEN ? "enabled" : "not configured"}).
            </CardDescription>
          </CardHeader>
        </Card>
        <Card className="gap-2 p-5">
          <CardHeader className="p-0">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Film className="size-4" /> Recording URL overrides
            </CardTitle>
            <CardDescription className="text-xs leading-relaxed">
              Settings save automatically per project in this browser. For automated video captures without changing your saved preset, append{" "}
              <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">?quality=cinematic</code> (or{" "}
              <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">performance</code>,{" "}
              <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">balanced</code>,{" "}
              <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">high</code>) to the viewer URL.
            </CardDescription>
          </CardHeader>
        </Card>
      </div>
    </div>
  );
}
