import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Receipt } from "../../api/types";
import { formatTime } from "../../lib/format";
import { PanelSection } from "./PanelSection";

export function ReceiptsSection({ receipts, loading }: { receipts: Receipt[]; loading: boolean }) {
  return (
    <PanelSection title={`Receipts${loading ? "" : ` (${receipts.length} logged PangeAI calls)`}`}>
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
    </PanelSection>
  );
}
