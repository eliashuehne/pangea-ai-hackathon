import { ShieldCheck } from "lucide-react";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { CityCheck, Receipt } from "../../api/types";
import { ReceiptChip } from "../../components/ReceiptChip";
import { PassBadge } from "../../components/StatusBadge";
import { formatInt, formatShare } from "../../lib/format";

function yesNo(value: boolean | null): string {
  return value === null ? "n/a" : value ? "yes" : "no";
}

export function CheckCard({ check, receipts }: { check: CityCheck; receipts: Map<string, Receipt> }) {
  return (
    <Card className="gap-4">
      <CardHeader className="max-sm:has-data-[slot=card-action]:grid-cols-1">
        <CardTitle className="flex items-center gap-2">
          <ShieldCheck className="size-4 text-sky-400" aria-hidden /> City check
        </CardTitle>
        <CardDescription>
          check_city counts residents and the residents in each hazard zone
          {check.data_version ? ` (data ${check.data_version})` : ""}.
        </CardDescription>
        <CardAction className="max-sm:col-start-1 max-sm:row-span-1 max-sm:row-start-3 max-sm:justify-self-start">
          <ReceiptChip callId={check.call_id} receipts={receipts} label="check_city" />
        </CardAction>
      </CardHeader>
      <CardContent className="grid gap-5">
        <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
          <div>
            <p className="text-muted-foreground text-sm">Residents</p>
            <p className="text-3xl font-semibold tabular-nums">{formatInt(check.residents)}</p>
          </div>
          <div className="flex flex-wrap gap-2 pb-1">
            <PassBadge pass={check.population_passes}>
              {check.population_passes ? "Pass" : "Fail"}: at least {formatInt(check.population_minimum)} residents
            </PassBadge>
            <PassBadge pass={check.hazards_pass}>
              {check.hazards_pass ? "Pass" : "Fail"}: {formatInt(check.hazards_passing)} of at least{" "}
              {formatInt(check.hazards_minimum)} hazards reach the threshold
            </PassBadge>
          </div>
        </div>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Hazard</TableHead>
              <TableHead>Modelled</TableHead>
              <TableHead>Meets threshold</TableHead>
              <TableHead className="text-right">Residents in zone</TableHead>
              <TableHead className="text-right">Zone share</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {check.hazards.map((hazard) => (
              <TableRow key={hazard.layer}>
                <TableCell className="whitespace-normal">
                  <span className="font-medium">{hazard.title}</span>
                  {hazard.city_wide ? <span className="text-muted-foreground"> (city-wide)</span> : null}
                  {hazard.reason ? <p className="text-muted-foreground text-xs">{hazard.reason}</p> : null}
                </TableCell>
                <TableCell>{yesNo(hazard.modelled)}</TableCell>
                <TableCell>
                  <PassBadge pass={hazard.meets_threshold}>{yesNo(hazard.meets_threshold)}</PassBadge>
                </TableCell>
                <TableCell className="text-right tabular-nums">{formatInt(hazard.residents_in_zone)}</TableCell>
                <TableCell className="text-right tabular-nums">{formatShare(hazard.zone_share)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <p className="text-muted-foreground text-xs">
          Every number in this card comes from the check_city call {check.call_id}.
        </p>
      </CardContent>
    </Card>
  );
}
