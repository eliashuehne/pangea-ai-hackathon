import { useId } from "react";
import { Label } from "@/components/ui/label";
import { timeOptions, type CityModel, type ViewPreferences } from "./viewPreferences";

const selectStyle = "border-input bg-background text-foreground focus-visible:ring-ring h-9 w-full rounded-md border px-3 text-sm focus-visible:ring-2";

export function ViewOptions({
  value,
  onChange,
}: {
  value: ViewPreferences;
  onChange: (value: ViewPreferences) => void;
}) {
  const id = useId();

  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div className="grid gap-2">
        <Label htmlFor={`${id}-time`}>Time of day</Label>
        <select
          id={`${id}-time`}
          className={selectStyle}
          value={value.time}
          onChange={(event) => onChange({ ...value, time: event.target.value as ViewPreferences["time"] })}
        >
          {timeOptions.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
        </select>
      </div>
      {import.meta.env.VITE_CESIUM_ION_TOKEN ? (
        <div className="grid gap-2">
          <Label htmlFor={`${id}-model`}>City model</Label>
          <select
            id={`${id}-model`}
            className={selectStyle}
            value={value.model}
            onChange={(event) => onChange({ ...value, model: event.target.value as CityModel })}
          >
            <option value="generated">Generated</option>
            <option value="photoreal">Photoreal</option>
          </select>
        </div>
      ) : null}
    </div>
  );
}
