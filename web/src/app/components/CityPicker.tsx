import { Check, ChevronsUpDown, Loader2, MapPin, X } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { usePlaceSuggestions } from "../api/hooks";
import type { PlaceSuggestion } from "../api/types";
import { formatResidents } from "../lib/format";

function subtitle(place: PlaceSuggestion): string {
  const parts = [place.region, place.country].filter(Boolean).join(", ");
  return `${parts} · ${formatResidents(place.population)}`;
}

interface CityPickerProps {
  value: PlaceSuggestion | null;
  onChange: (place: PlaceSuggestion | null) => void;
  autoFocus?: boolean;
}

// Accessible combobox for the new project city search. The Open-Meteo
// suggestions are filtered server-side, so cmdk filtering is off.
export function CityPicker({ value, onChange, autoFocus }: CityPickerProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query), 250);
    return () => clearTimeout(timer);
  }, [query]);

  const suggest = usePlaceSuggestions(debounced);
  const suggestions = suggest.data?.suggestions ?? [];

  return (
    <div className="grid gap-2">
      <label htmlFor={id} className="text-sm font-medium leading-none">
        City
      </label>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            id={id}
            variant="outline"
            role="combobox"
            aria-expanded={open}
            autoFocus={autoFocus}
            className="h-auto min-h-9 w-full justify-between font-normal"
          >
            {value ? (
              <span className="flex min-w-0 items-center gap-2 text-left">
                <MapPin className="text-muted-foreground" />
                <span className="min-w-0">
                  <span className="block truncate">{value.name}</span>
                  <span className="text-muted-foreground block truncate text-xs">
                    {subtitle(value)}
                  </span>
                </span>
              </span>
            ) : (
              <span className="text-muted-foreground">Search a city, for example Lisbon</span>
            )}
            <span className="ml-2 flex shrink-0 items-center gap-1">
              {value ? (
                <span
                  role="button"
                  aria-label="Clear the selected city"
                  tabIndex={-1}
                  className="text-muted-foreground hover:text-foreground rounded-sm p-0.5"
                  onClick={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    onChange(null);
                    setQuery("");
                    setDebounced("");
                  }}
                >
                  <X className="size-4" />
                </span>
              ) : null}
              <ChevronsUpDown className="text-muted-foreground size-4" />
            </span>
          </Button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="w-[var(--radix-popper-anchor-width)] p-0"
        >
          <Command shouldFilter={false}>
            <CommandInput
              placeholder="Type a city name"
              value={query}
              onValueChange={setQuery}
              autoFocus
            />
            <CommandList>
              {suggest.isError ? (
                <div className="text-muted-foreground py-6 text-center text-sm">
                  City search is unavailable. Try again in a moment.
                </div>
              ) : suggest.isPending && query.trim().length >= 2 ? (
                <div className="text-muted-foreground flex items-center justify-center gap-2 py-6 text-sm">
                  <Loader2 className="size-4 animate-spin" /> Searching
                </div>
              ) : (
                <>
                  <CommandEmpty>
                    {query.trim().length < 2
                      ? "Type at least 2 characters."
                      : "No city with at least 100,000 residents matches."}
                  </CommandEmpty>
                  <CommandGroup>
                    {suggestions.map((place) => {
                      const key = `${place.name}|${place.country_code}|${place.region ?? ""}|${place.lat}`;
                      const selected =
                        value?.name === place.name && value?.country_code === place.country_code;
                      return (
                        <CommandItem
                          key={key}
                          value={key}
                          onSelect={() => {
                            onChange(place);
                            setQuery("");
                            setDebounced("");
                            setOpen(false);
                          }}
                        >
                          <Check className={cn(selected ? "opacity-100" : "opacity-0")} />
                          <span className="min-w-0">
                            <span className="block truncate">{place.name}</span>
                            <span className="text-muted-foreground block truncate text-xs">
                              {subtitle(place)}
                            </span>
                          </span>
                        </CommandItem>
                      );
                    })}
                  </CommandGroup>
                </>
              )}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  );
}
