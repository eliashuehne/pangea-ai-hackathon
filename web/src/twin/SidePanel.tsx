import { X } from "lucide-react";
import { useEffect, useId, useRef } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function SidePanel({
  open,
  onOpenChange,
  title,
  titleId,
  widthClassName = "max-w-md",
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  titleId?: string;
  widthClassName?: string;
  children: React.ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const generatedId = useId();
  const headingId = titleId ?? generatedId;

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  return (
    <dialog
      ref={dialog}
      aria-labelledby={headingId}
      className={cn(
        "bg-background text-foreground border-border pointer-events-auto fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full overflow-y-auto border-l px-6 py-5 shadow-2xl backdrop:bg-black/35",
        widthClassName,
      )}
      onClose={() => onOpenChange(false)}
      onClick={(event) => {
        if (event.target === dialog.current) onOpenChange(false);
      }}
    >
      <div className="mb-6 flex items-center justify-between gap-4">
        <h2 className="text-lg font-semibold" id={headingId}>{title}</h2>
        <Button
          aria-label={`Close ${title.toLowerCase()}`}
          size="icon-sm"
          variant="ghost"
          onClick={() => onOpenChange(false)}
        >
          <X />
        </Button>
      </div>
      {children}
    </dialog>
  );
}
