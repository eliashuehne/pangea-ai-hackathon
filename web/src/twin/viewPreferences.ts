import type { TimeOfDay } from "./scene/Atmosphere";

export type CityModel = "generated" | "photoreal";

export interface ViewPreferences {
  time: TimeOfDay;
  model: CityModel;
}

export const timeOptions: { value: TimeOfDay; label: string }[] = [
  { value: "day", label: "Day" },
  { value: "golden", label: "Golden hour" },
  { value: "night", label: "Night" },
];

export function defaultViewPreferences(): ViewPreferences {
  return {
    time: "golden",
    model: import.meta.env.VITE_CESIUM_ION_TOKEN ? "photoreal" : "generated",
  };
}

export function readViewPreferences(project: string): ViewPreferences {
  const defaults = defaultViewPreferences();
  try {
    const saved = JSON.parse(localStorage.getItem(`twin-view:${project}`) ?? "null");
    if (saved && timeOptions.some(({ value }) => value === saved.time)) {
      return { time: saved.time, model: saved.model === "generated" ? "generated" : defaults.model };
    }
  } catch {
    // The viewer can still use the defaults when storage is unavailable.
  }
  return defaults;
}

export function saveViewPreferences(project: string, preferences: ViewPreferences) {
  try {
    localStorage.setItem(`twin-view:${project}`, JSON.stringify(preferences));
  } catch {
    // The controls still apply for the current session.
  }
}
