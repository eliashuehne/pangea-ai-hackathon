import { Settings } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { SidePanel } from "./SidePanel";
import { ViewOptions } from "./ViewOptions";
import type { ViewPreferences } from "./viewPreferences";

export function ViewerSettings({
  value,
  onChange,
}: {
  value: ViewPreferences;
  onChange: (value: ViewPreferences) => void;
}) {
  const [open, setOpen] = useState(false);

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
        <Settings /> Settings
      </Button>
      <SidePanel open={open} onOpenChange={setOpen} title="Viewer settings" titleId="viewer-settings-title">
        <ViewOptions value={value} onChange={onChange} />
      </SidePanel>
    </>
  );
}
