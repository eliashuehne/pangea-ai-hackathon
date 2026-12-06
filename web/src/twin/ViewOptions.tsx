import { useId } from "react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import {
  applyQualityPreset,
  QUALITY_PRESET_INFO,
  timeOptions,
  updateGraphicsSetting,
  type AntialiasingMode,
  type AssetDetail,
  type CityModel,
  type ResolutionScale,
  type ShadowQuality,
  type TrafficDensity,
  type TreeDetail,
  type ViewPreferences,
} from "./viewPreferences";

const selectStyle =
  "border-input bg-background text-foreground focus-visible:ring-ring h-9 w-full rounded-md border px-3 text-sm focus-visible:ring-2";

export function ViewOptions({
  value,
  onChange,
  layout = "compact",
}: {
  value: ViewPreferences;
  onChange: (value: ViewPreferences) => void;
  layout?: "compact" | "page";
}) {
  const id = useId();
  const isPage = layout === "page";

  return (
    <div className="grid gap-6">
      <section className="grid gap-3">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold">Quality preset</h3>
            {isPage ? (
              <p className="text-muted-foreground text-xs">
                All presets use viewport-frustum agent spawning, distance LOD, and sparse flood meshes.
              </p>
            ) : null}
          </div>
          {value.preset === "custom" ? <Badge variant="secondary">Custom</Badge> : null}
        </div>
        <div className={cn("grid gap-2", isPage ? "sm:grid-cols-2 lg:grid-cols-4" : "grid-cols-2")}>
          {QUALITY_PRESET_INFO.map((preset) => {
            const active = value.preset === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                aria-pressed={active}
                onClick={() => onChange(applyQualityPreset(value, preset.id))}
                className={cn(
                  "rounded-lg border p-3 text-left transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "border-primary bg-primary/10"
                    : "border-border bg-card hover:border-primary/40 hover:bg-accent/50",
                )}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-sm font-semibold">{preset.label}</span>
                  {active ? <Badge variant="default" className="text-[10px]">Active</Badge> : null}
                </div>
                <p className="text-muted-foreground mt-0.5 text-xs">{preset.tagline}</p>
                {isPage ? <p className="text-muted-foreground mt-2 text-xs leading-relaxed">{preset.summary}</p> : null}
              </button>
            );
          })}
        </div>
      </section>

      <Separator />

      <section className={cn("grid gap-4", isPage ? "lg:grid-cols-3" : "grid-cols-1")}>
        <Card className={cn("gap-4", isPage ? "p-5" : "border-0 bg-transparent p-0 shadow-none")}>
          <h3 className="text-sm font-semibold">Scene & atmosphere</h3>
          <div className="grid gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-time`}>Time of day</Label>
              <select
                id={`${id}-time`}
                className={selectStyle}
                value={value.time}
                onChange={(e) => onChange({ ...value, time: e.target.value as ViewPreferences["time"] })}
              >
                {timeOptions.map(({ value: v, label }) => (
                  <option key={v} value={v}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            {import.meta.env.VITE_CESIUM_ION_TOKEN ? (
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-model`}>City model</Label>
                <select
                  id={`${id}-model`}
                  className={selectStyle}
                  value={value.model}
                  onChange={(e) => onChange({ ...value, model: e.target.value as CityModel })}
                >
                  <option value="generated">Generated</option>
                  <option value="photoreal">Photoreal</option>
                </select>
              </div>
            ) : null}
            <div className="flex items-center justify-between gap-2 pt-1">
              <div>
                <Label htmlFor={`${id}-trackpad`}>Trackpad 2-finger orbit</Label>
                {isPage ? (
                  <p className="text-muted-foreground text-xs">
                    Two-finger swipe orbits and tilts; pinch zooms. Option+swipe always orbits.
                  </p>
                ) : null}
              </div>
              <Switch
                id={`${id}-trackpad`}
                checked={value.trackpadOrbit}
                onCheckedChange={(c) => onChange({ ...value, trackpadOrbit: c })}
              />
            </div>
          </div>
        </Card>

        <Card className={cn("gap-4", isPage ? "p-5" : "border-0 bg-transparent p-0 shadow-none")}>
          <h3 className="text-sm font-semibold">Display & lighting</h3>
          <div className="grid gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-res`}>Resolution scale (max DPR)</Label>
              <select
                id={`${id}-res`}
                className={selectStyle}
                value={String(value.resolutionScale)}
                onChange={(e) =>
                  onChange(updateGraphicsSetting(value, { resolutionScale: Number(e.target.value) as ResolutionScale }))
                }
              >
                <option value="0.75">0.75x (Fastest)</option>
                <option value="1">1.0x (Standard)</option>
                <option value="1.5">1.5x (Crisp Retina)</option>
                <option value="2">2.0x (Ultra / Video)</option>
              </select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-shadows`}>Sun shadows</Label>
              <select
                id={`${id}-shadows`}
                className={selectStyle}
                value={value.shadows}
                onChange={(e) =>
                  onChange(updateGraphicsSetting(value, { shadows: e.target.value as ShadowQuality }))
                }
              >
                <option value="off">Off</option>
                <option value="medium">Medium (1024px)</option>
                <option value="high">High (2048px)</option>
                <option value="ultra">Ultra (4096px + trunks & people)</option>
              </select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-aa`}>Anti-aliasing</Label>
              <select
                id={`${id}-aa`}
                className={selectStyle}
                value={value.antialiasing}
                onChange={(e) =>
                  onChange(updateGraphicsSetting(value, { antialiasing: e.target.value as AntialiasingMode }))
                }
              >
                <option value="off">Off</option>
                <option value="smaa">SMAA</option>
              </select>
            </div>
            <div className="flex items-center justify-between gap-2 pt-1">
              <div>
                <Label htmlFor={`${id}-ao`}>Ambient occlusion (N8AO)</Label>
                {isPage ? <p className="text-muted-foreground text-xs">Contact shadows in corners and alleys.</p> : null}
              </div>
              <Switch
                id={`${id}-ao`}
                checked={value.ambientOcclusion}
                onCheckedChange={(c) => onChange(updateGraphicsSetting(value, { ambientOcclusion: c }))}
              />
            </div>
            <div className="flex items-center justify-between gap-2">
              <div>
                <Label htmlFor={`${id}-bloom`}>Bloom</Label>
                {isPage ? <p className="text-muted-foreground text-xs">Soft glow on lit night windows and highlights.</p> : null}
              </div>
              <Switch
                id={`${id}-bloom`}
                checked={value.bloom}
                onCheckedChange={(c) => onChange(updateGraphicsSetting(value, { bloom: c }))}
              />
            </div>
            <div className="flex items-center justify-between gap-2">
              <div>
                <Label htmlFor={`${id}-tilt`}>Tilt-shift blur (model look)</Label>
                {isPage ? <p className="text-muted-foreground text-xs">Miniature depth blur when using ?look=model.</p> : null}
              </div>
              <Switch
                id={`${id}-tilt`}
                checked={value.tiltShift}
                onCheckedChange={(c) => onChange(updateGraphicsSetting(value, { tiltShift: c }))}
              />
            </div>
          </div>
        </Card>

        <Card className={cn("gap-4", isPage ? "p-5" : "border-0 bg-transparent p-0 shadow-none")}>
          <h3 className="text-sm font-semibold">World & assets</h3>
          <div className="grid gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-asset`}>Asset geometry detail</Label>
              <select
                id={`${id}-asset`}
                className={selectStyle}
                value={value.assetDetail}
                onChange={(e) =>
                  onChange(updateGraphicsSetting(value, { assetDetail: e.target.value as AssetDetail }))
                }
              >
                <option value="efficient">Efficient (low-poly cars & canopies)</option>
                <option value="high">High (rounded cars, full foliage)</option>
              </select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-trees`}>Tree draw & shadow range</Label>
              <select
                id={`${id}-trees`}
                className={selectStyle}
                value={value.treeDetail}
                onChange={(e) =>
                  onChange(updateGraphicsSetting(value, { treeDetail: e.target.value as TreeDetail }))
                }
              >
                <option value="low">Low (close range, no tree shadows)</option>
                <option value="medium">Medium (balanced draw distance)</option>
                <option value="high">High (far horizon & wide shadows)</option>
              </select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-traffic`}>Cars & pedestrians density</Label>
              <select
                id={`${id}-traffic`}
                className={selectStyle}
                value={value.trafficDensity}
                onChange={(e) =>
                  onChange(updateGraphicsSetting(value, { trafficDensity: e.target.value as TrafficDensity }))
                }
              >
                <option value="off">Off</option>
                <option value="low">Low (450 cars / 300 people)</option>
                <option value="medium">Medium (1,100 cars / 900 people)</option>
                <option value="high">High (2,200 cars / 2,600 people)</option>
              </select>
              {isPage ? (
                <p className="text-muted-foreground text-xs">
                  Agents spawn inside the camera viewport and scale down automatically when zoomed out.
                </p>
              ) : null}
            </div>
          </div>
        </Card>
      </section>
    </div>
  );
}
