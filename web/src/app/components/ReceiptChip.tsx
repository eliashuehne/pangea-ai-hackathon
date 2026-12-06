import { ReceiptText } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Receipt } from "../api/types";

// Shows the call_id of a logged PangeAI call; the tooltip names the tool and its summary when known.
export function ReceiptChip({
  callId,
  receipts,
  label,
}: {
  callId: string;
  receipts?: Map<string, Receipt>;
  label?: string;
}) {
  const receipt = receipts?.get(callId);
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          className="inline-flex items-center gap-1 rounded border border-border bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
        >
          <ReceiptText className="size-3" aria-hidden />
          {label ? `${label} ` : ""}
          {callId}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs">
        <p className="font-medium">{receipt?.tool ?? "PangeAI call"}</p>
        <p>call_id {callId}</p>
        {receipt?.summary ? <p className="mt-1 opacity-80">{receipt.summary}</p> : null}
        {receipt?.data_version ? <p className="opacity-60">data {receipt.data_version}</p> : null}
      </TooltipContent>
    </Tooltip>
  );
}
