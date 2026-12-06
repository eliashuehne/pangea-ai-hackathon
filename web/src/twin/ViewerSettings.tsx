import { RotateCcw, Settings, SlidersHorizontal } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { GIT_SHA, GIT_SHORT_SHA } from "@/lib/buildInfo";
import { SidePanel } from "./SidePanel";
import { ViewOptions } from "./ViewOptions";
import { defaultViewPreferences, type ViewPreferences } from "./viewPreferences";

const PRESET_LABEL: Record<ViewPreferences["preset"], string> = {
  performance: "Perf",
  balanced: "Balanced",
  high: "High",
  cinematic: "Cinematic",
  custom: "Custom",
};

export function ViewerSettings({
  project,
  value,
  onChange,
}: {
  project: string;
  value: ViewPreferences;
  onChange: (value: ViewPreferences) => void;
}) {
  const [open, setOpen] = useState(false);

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
        <Settings />
        <span className="hidden sm:inline">Settings</span>
        <Badge variant="secondary" className="hidden md:inline-flex text-[10px]">
          {PRESET_LABEL[value.preset]}
        </Badge>
      </Button>
      <SidePanel open={open} onOpenChange={setOpen} title="Rendering settings" titleId="viewer-settings-title">
        <ViewOptions value={value} onChange={onChange} layout="compact" />
        <Separator className="my-5" />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button asChild variant="outline" size="sm">
            <Link to={`/projects/${encodeURIComponent(project)}/settings`}>
              <SlidersHorizontal /> Full settings page
            </Link>
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() =>
              onChange({ ...defaultViewPreferences(), time: value.time, model: value.model, trackpadOrbit: value.trackpadOrbit })
            }
          >
            <RotateCcw /> Reset
          </Button>
        </div>
        <p className="text-muted-foreground mt-4 font-mono text-[11px]" title={`Deployed commit ${GIT_SHA}`}>
          Build {GIT_SHORT_SHA}
        </p>
      </SidePanel>
    </>
  );
}
