import { ChevronDown, ReceiptText } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import type { Receipt } from "../../api/types";
import { formatTime } from "../../lib/format";

export function ReceiptsSection({ receipts, loading }: { receipts: Receipt[]; loading: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <Collapsible open={open} onOpenChange={setOpen} asChild>
      <Card className="gap-0 py-0">
        <CardHeader className="py-3">
          <CollapsibleTrigger asChild>
            <Button variant="ghost" className="-mx-2 justify-between px-2">
              <CardTitle className="flex items-center gap-2">
                <ReceiptText className="size-4 text-sky-400" aria-hidden /> Receipts
                <span className="text-muted-foreground font-normal">
                  {loading ? "" : `${receipts.length} logged PangeAI calls`}
                </span>
              </CardTitle>
              <ChevronDown className={cn("transition-transform", open && "rotate-180")} />
            </Button>
          </CollapsibleTrigger>
        </CardHeader>
        <CollapsibleContent>
          <CardContent className="pb-4">
            {receipts.length === 0 ? (
              <p className="text-muted-foreground text-sm">No PangeAI calls are logged for this project yet.</p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Tool</TableHead>
                    <TableHead>call_id</TableHead>
                    <TableHead>Summary</TableHead>
                    <TableHead>Time (UTC log)</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {receipts.map((receipt) => (
                    <TableRow key={receipt.call_id}>
                      <TableCell className="font-medium">{receipt.tool}</TableCell>
                      <TableCell className="font-mono text-xs">{receipt.call_id}</TableCell>
                      <TableCell className="text-muted-foreground whitespace-normal">{receipt.summary ?? ""}</TableCell>
                      <TableCell className="text-muted-foreground text-xs">{formatTime(receipt.ts_utc)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </CollapsibleContent>
      </Card>
    </Collapsible>
  );
}
