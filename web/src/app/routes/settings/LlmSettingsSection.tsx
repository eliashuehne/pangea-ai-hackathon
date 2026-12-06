import { Loader2, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAdminLlmSettings, useUpdateAdminLlmSettings } from "../../api/hooks";
import type { LlmProviderId } from "../../api/types";

const CUSTOM_MODEL = "__custom__";

export function LlmSettingsSection({ enabled }: { enabled: boolean }) {
  const settings = useAdminLlmSettings(enabled);
  const update = useUpdateAdminLlmSettings();
  const [provider, setProvider] = useState<LlmProviderId>("nvidia");
  const [model, setModel] = useState("");

  useEffect(() => {
    if (!settings.data) return;
    setProvider(settings.data.provider);
    setModel(settings.data.model);
  }, [settings.data]);

  if (!enabled) return null;

  const data = settings.data;
  const activeOption = data?.providers.find((entry) => entry.id === provider);
  const presets = activeOption?.models ?? [];
  const selectValue = presets.includes(model) ? model : CUSTOM_MODEL;
  const trimmedModel = model.trim() || activeOption?.default_model || "";
  const dirty = Boolean(data && (provider !== data.provider || trimmedModel !== data.model));

  function handleProviderChange(nextProvider: LlmProviderId) {
    setProvider(nextProvider);
    const nextOption = data?.providers.find((entry) => entry.id === nextProvider);
    if (nextOption) {
      setModel(nextOption.default_model);
    }
  }

  function handleSave(event: React.FormEvent) {
    event.preventDefault();
    if (!data) return;
    update.mutate(
      { provider, model: trimmedModel },
      {
        onSuccess: (saved) => {
          toast.success(`Planner set to ${saved.model}`, {
            description: `Save the city will call ${saved.providers.find((p) => p.id === saved.provider)?.label ?? saved.provider}.`,
          });
        },
      },
    );
  }

  return (
    <section className="grid gap-3 border-t pt-5" aria-labelledby="admin-llm">
      <h2 id="admin-llm" className="text-base font-semibold">Save the city planner model</h2>
      {settings.isPending ? (
        <p role="status" className="text-sm">Loading planner settings…</p>
      ) : settings.isError ? (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span role="status">Could not load planner settings.</span>
          <Button size="sm" variant="outline" onClick={() => void settings.refetch()}>Retry</Button>
        </div>
      ) : data ? (
        <form className="grid max-w-xl gap-4" onSubmit={handleSave}>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor="llm-provider">Provider</Label>
              <Select value={provider} onValueChange={(value) => handleProviderChange(value as LlmProviderId)}>
                <SelectTrigger id="llm-provider" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {data.providers.map((option) => (
                    <SelectItem key={option.id} value={option.id}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="llm-preset">Model preset</Label>
              <Select
                value={selectValue}
                onValueChange={(value) => {
                  if (value !== CUSTOM_MODEL) setModel(value);
                }}
              >
                <SelectTrigger id="llm-preset" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {presets.map((item) => (
                    <SelectItem key={item} value={item}>
                      {item}
                    </SelectItem>
                  ))}
                  <SelectItem value={CUSTOM_MODEL}>Custom model</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor="llm-model">Model identifier</Label>
            <Input
              id="llm-model"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              placeholder={activeOption?.default_model}
            />
            {activeOption ? (
              <p className="text-muted-foreground text-xs">
                The worker reads <code className="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">{activeOption.key_env}</code>.
                Without that key, Save the city uses its registry step order.
              </p>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" size="sm" disabled={!dirty || update.isPending}>
              {update.isPending ? <Loader2 className="animate-spin" /> : null}
              Save model
            </Button>
            {activeOption && model !== activeOption.default_model ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setModel(activeOption.default_model)}
              >
                <RotateCcw /> Use default
              </Button>
            ) : null}
          </div>
        </form>
      ) : null}
    </section>
  );
}
