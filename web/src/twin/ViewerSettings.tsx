import { Settings, X } from "lucide-react";
import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { ViewOptions } from "./ViewOptions";
import type { ViewPreferences } from "./viewPreferences";

export function ViewerSettings({
  value,
  onChange,
}: {
  value: ViewPreferences;
  onChange: (value: ViewPreferences) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => dialog.current?.showModal()}>
        <Settings /> Settings
      </Button>
      <dialog
        ref={dialog}
        aria-labelledby="viewer-settings-title"
        className="bg-background text-foreground border-border fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-md overflow-y-auto border-l px-6 py-5 shadow-2xl backdrop:bg-black/35"
      >
        <div className="mb-6 flex items-center justify-between gap-4">
          <h2 className="text-lg font-semibold" id="viewer-settings-title">Viewer settings</h2>
          <form method="dialog">
            <Button aria-label="Close viewer settings" size="icon-sm" variant="ghost"><X /></Button>
          </form>
        </div>
        <ViewOptions value={value} onChange={onChange} />
      </dialog>
    </>
  );
}
