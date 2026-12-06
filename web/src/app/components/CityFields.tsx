import { z } from "zod";
import type { Control, FieldValues, Path } from "react-hook-form";
import { FormControl, FormDescription, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ADMIN_LEVELS } from "../lib/format";
import type { CityQuery } from "../api/types";

export const ANY_LEVEL = "any";

export const cityShape = {
  city: z.string().trim().min(1, "Enter the city name.").max(200, "Use at most 200 characters."),
  country: z.string().trim().max(100, "Use at most 100 characters."),
  adminLevel: z.string(),
};

export interface CityValues {
  city: string;
  country: string;
  adminLevel: string;
}

export function toCityQuery(values: CityValues): CityQuery {
  return {
    name: values.city.trim(),
    country: values.country.trim() || null,
    admin_level: values.adminLevel === ANY_LEVEL ? null : Number(values.adminLevel),
  };
}

export function fromCityQuery(query: CityQuery | null | undefined): CityValues {
  return {
    city: query?.name ?? "",
    country: query?.country ?? "",
    adminLevel: query?.admin_level ? String(query.admin_level) : ANY_LEVEL,
  };
}

export function CityFields<T extends FieldValues & CityValues>({ control }: { control: Control<T> }) {
  return (
    <>
      <FormField
        control={control}
        name={"city" as Path<T>}
        render={({ field }) => (
          <FormItem>
            <FormLabel>City</FormLabel>
            <FormControl>
              <Input placeholder="Valencia" autoComplete="off" {...field} />
            </FormControl>
            <FormDescription>The name as OpenStreetMap spells it works best, for example "Lisboa".</FormDescription>
            <FormMessage />
          </FormItem>
        )}
      />
      <div className="grid gap-6 sm:grid-cols-2">
        <FormField
          control={control}
          name={"country" as Path<T>}
          render={({ field }) => (
            <FormItem>
              <FormLabel>Country (optional)</FormLabel>
              <FormControl>
                <Input placeholder="Spain" autoComplete="off" {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={control}
          name={"adminLevel" as Path<T>}
          render={({ field }) => (
            <FormItem>
              <FormLabel>Admin level (optional)</FormLabel>
              <Select value={field.value} onValueChange={field.onChange}>
                <FormControl>
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                </FormControl>
                <SelectContent>
                  <SelectItem value={ANY_LEVEL}>Any level</SelectItem>
                  {ADMIN_LEVELS.map((level) => (
                    <SelectItem key={level.value} value={String(level.value)}>
                      {level.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <FormMessage />
            </FormItem>
          )}
        />
      </div>
      <p className="text-muted-foreground text-sm">
        OpenStreetMap admin levels differ by country. A city is level 8 in Spain and Germany, and a
        Portuguese municipality such as Lisboa is level 7.
      </p>
    </>
  );
}
