import { RotateCcw, Settings, SlidersHorizontal, X } from "lucide-react";
import { useRef } from "react";
import { Link } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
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
  const dialog = useRef<HTMLDialogElement>(null);

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => dialog.current?.showModal()}>
        <Settings />
        <span className="hidden sm:inline">Settings</span>
        <Badge variant="secondary" className="hidden md:inline-flex text-[10px]">
          {PRESET_LABEL[value.preset]}
        </Badge>
      </Button>
      <dialog
        ref={dialog}
        aria-labelledby="viewer-settings-title"
        className="bg-background text-foreground border-border fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-md overflow-y-auto border-l px-6 py-5 shadow-2xl backdrop:bg-black/35"
      >
        <div className="mb-5 flex items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <h2 className="text-lg font-semibold" id="viewer-settings-title">Rendering settings</h2>
          </div>
          <form method="dialog">
            <Button aria-label="Close viewer settings" size="icon-sm" variant="ghost"><X /></Button>
          </form>
        </div>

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
            onClick={() => onChange({ ...defaultViewPreferences(), time: value.time, model: value.model })}
          >
            <RotateCcw /> Reset
          </Button>
        </div>
      </dialog>
    </>
  );
}
