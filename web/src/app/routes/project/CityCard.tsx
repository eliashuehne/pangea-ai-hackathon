import { MapPin } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { Place, Receipt } from "../../api/types";
import { ReceiptChip } from "../../components/ReceiptChip";
import { formatKm2 } from "../../lib/format";

export function CityCard({ place, receipts }: { place: Place; receipts: Map<string, Receipt> }) {
  return (
    <Card className="gap-4">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <MapPin className="size-4 text-sky-400" aria-hidden /> City
        </CardTitle>
        <CardDescription>{place.display_name}</CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
          <div>
            <dt className="text-muted-foreground">Area</dt>
            <dd className="flex flex-wrap items-center gap-2">
              {formatKm2(place.area_km2)}
              {place.call_id ? <ReceiptChip callId={place.call_id} receipts={receipts} /> : null}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Admin level</dt>
            <dd>{place.admin_level ?? "n/a"}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Country</dt>
            <dd>{place.country ?? "n/a"}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Boundary reference</dt>
            <dd className="font-mono text-xs leading-5">{place.ref}</dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  );
}
