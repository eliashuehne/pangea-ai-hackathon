import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, Loader2 } from "lucide-react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import { useCreateProject } from "../api/hooks";
import { ANY_LEVEL, CityFields, cityShape, toCityQuery } from "../components/CityFields";

const schema = z.object({
  name: z.string().trim().min(1, "Enter a project name.").max(120, "Use at most 120 characters."),
  ...cityShape,
});

type Values = z.infer<typeof schema>;

export function NewProjectRoute() {
  const navigate = useNavigate();
  const create = useCreateProject();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", city: "", country: "", adminLevel: ANY_LEVEL },
  });

  function onSubmit(values: Values) {
    create.mutate(
      { name: values.name.trim(), city: toCityQuery(values) },
      { onSuccess: (project) => navigate(`/projects/${encodeURIComponent(project.id)}`) },
    );
  }

  return (
    <div className="mx-auto grid max-w-2xl gap-6">
      <Button asChild variant="ghost" size="sm" className="justify-self-start">
        <Link to="/">
          <ArrowLeft /> Projects
        </Link>
      </Button>
      <Card>
        <CardHeader>
          <CardTitle className="text-xl">New project</CardTitle>
          <CardDescription>
            The worker looks up the city boundary with find_place and checks residents and hazards with
            check_city. The hackathon requires at least 100,000 residents and two hazards that reach the
            threshold.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Form {...form}>
            <form onSubmit={form.handleSubmit(onSubmit)} className="grid gap-6" noValidate>
              <FormField
                control={form.control}
                name="name"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Project name</FormLabel>
                    <FormControl>
                      <Input placeholder="Valencia redesign" autoComplete="off" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <Separator />
              <CityFields control={form.control} />
              <div className="flex justify-end gap-2">
                <Button asChild variant="outline">
                  <Link to="/">Cancel</Link>
                </Button>
                <Button type="submit" disabled={create.isPending}>
                  {create.isPending ? <Loader2 className="animate-spin" /> : null}
                  Create project
                </Button>
              </div>
            </form>
          </Form>
        </CardContent>
      </Card>
    </div>
  );
}
