import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, Search } from "lucide-react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Form } from "@/components/ui/form";
import { useLocate } from "../../api/hooks";
import type { CityQuery } from "../../api/types";
import { CityFields, cityShape, fromCityQuery, toCityQuery, type CityValues } from "../../components/CityFields";

const schema = z.object(cityShape);

// Corrects the city name, country or admin level and runs find_place again.
export function LocateForm({ projectId, query }: { projectId: string; query: CityQuery | null }) {
  const locate = useLocate(projectId);
  const form = useForm<CityValues>({
    resolver: zodResolver(schema),
    defaultValues: fromCityQuery(query),
  });

  return (
    <Form {...form}>
      <form
        onSubmit={form.handleSubmit((values) => locate.mutate(toCityQuery(values)))}
        className="grid gap-6"
        noValidate
      >
        <CityFields control={form.control} />
        <div className="flex justify-end">
          <Button type="submit" disabled={locate.isPending}>
            {locate.isPending ? <Loader2 className="animate-spin" /> : <Search />}
            Find city again
          </Button>
        </div>
      </form>
    </Form>
  );
}
