import { ArrowUp, Loader2, Map, MessageSquare, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useCityChat, type ChatMessage, type ChatMapAction } from "@/app/api/planner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { SidePanel } from "../SidePanel";
import { twin } from "../core/store";

interface ThreadItem extends ChatMessage {
  tools?: string[];
  receipts?: string[];
  mapActions?: ChatMapAction[];
}

const TOOL_LABELS: Record<string, string> = {
  city_overview: "City overview",
  search_verified_numbers: "Verified numbers",
  list_city_proposals: "City plans",
  check_data_readiness: "Dataset coverage",
  inspect_layer: "Map layers",
};

const STARTERS = [
  "What are the biggest problems in this city?",
  "How does the Smart plan compare to Default?",
  "Which areas are most exposed to flooding?",
  "What data is missing for this city?",
];

export function CityChatPanel({
  project,
  cityName,
  grids,
  open,
  onOpenChange,
}: {
  project: string;
  cityName: string;
  grids?: string[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [messages, setMessages] = useState<ThreadItem[]>([]);
  const [draft, setDraft] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const chat = useCityChat(project);
  const hazardControls = twin.controls().filter(
    (control) => (control.group ?? "worst") === "worst" && control.grid && grids?.includes(control.grid),
  );

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, chat.isPending]);

  const send = (text: string) => {
    const clean = text.trim();
    if (!clean || chat.isPending) return;
    const nextHistory: ThreadItem[] = [...messages, { role: "user", content: clean }];
    setMessages(nextHistory);
    setDraft("");
    chat.mutate(
      nextHistory.map(({ role, content }) => ({ role, content })),
      {
        onSuccess: (res) => {
          setMessages((cur) => [
            ...cur,
            {
              role: "assistant",
              content: res.reply,
              tools: res.tools_used,
              receipts: res.receipt_ids,
              mapActions: res.map_actions,
            },
          ]);
        },
        onError: (err) => {
          setMessages((cur) => [
            ...cur,
            {
              role: "assistant",
              content: `Sorry, I couldn't check the city data right now (${err instanceof Error ? err.message : "network error"}).`,
            },
          ]);
        },
      },
    );
  };

  return (
    <SidePanel
      open={open}
      onOpenChange={onOpenChange}
      title={`Ask about ${cityName}`}
      titleId="surface-city-chat-title"
      widthClassName="max-w-md"
    >
      <div className="flex h-[calc(100dvh-108px)] flex-col gap-4">
        <div className="flex-1 space-y-3 overflow-y-auto pr-1">
          {messages.length === 0 ? (
            <div className="grid gap-4 pt-2">
              <div className="rounded-2xl border border-border bg-muted/40 p-4">
                <div className="flex items-center gap-2 text-sm font-medium">
                  <Sparkles className="size-4 text-emerald-600 dark:text-emerald-400" />
                  <span>City Data Assistant</span>
                </div>
                <p className="text-muted-foreground mt-1.5 text-xs leading-relaxed">
                  Ask about flood exposure, infrastructure risks, missing datasets, or how the Default and Smart plans compare. Answers check the stored city data directly.
                </p>
              </div>
              <div className="grid gap-2">
                <span className="text-muted-foreground text-xs font-medium">Try asking</span>
                {STARTERS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => send(q)}
                    className="border-border bg-card hover:border-primary/40 hover:bg-accent/50 flex items-center gap-2.5 rounded-xl border px-3.5 py-2.5 text-left text-xs font-medium transition-colors"
                  >
                    <MessageSquare className="text-muted-foreground size-3.5 shrink-0" />
                    <span>{q}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m, idx) => (
              <div
                key={idx}
                className={cn(
                  "flex flex-col gap-1.5",
                  m.role === "user" ? "items-end" : "items-start",
                )}
              >
                <div
                  className={cn(
                    "max-w-[90%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-line",
                    m.role === "user"
                      ? "bg-primary text-primary-foreground"
                      : "bg-muted text-foreground",
                  )}
                >
                  {m.content}
                </div>
                {m.mapActions?.length ? (
                  <div className="flex max-w-[90%] flex-wrap gap-1.5">
                    {m.mapActions.map((action) => {
                      const control = action.type === "show_hazard"
                        ? hazardControls.find(({ id }) => id === action.layer)
                        : undefined;
                      if (!control) return null;
                      return (
                        <Button
                          key={control.id}
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            twin.set({ on: { [control.id]: true }, progress: { [control.id]: 1 } });
                            onOpenChange(false);
                          }}
                        >
                          <Map aria-hidden="true" />
                          Show {control.label.toLowerCase()}
                        </Button>
                      );
                    })}
                  </div>
                ) : null}
                {m.role === "assistant" && (m.tools?.length || m.receipts?.length) ? (
                  <div className="flex max-w-[90%] flex-wrap gap-1 px-1">
                    {m.tools?.map((t) => (
                      <Badge key={t} variant="secondary" className="text-[10px] font-normal">
                        {TOOL_LABELS[t] ?? t}
                      </Badge>
                    ))}
                    {m.receipts?.slice(0, 3).map((r) => (
                      <Badge key={r} variant="outline" className="font-mono text-[10px] font-normal">
                        #{r.slice(0, 8)}
                      </Badge>
                    ))}
                  </div>
                ) : null}
              </div>
            ))
          )}

          {chat.isPending ? (
            <div className="flex items-center gap-2 rounded-2xl bg-muted px-3.5 py-2.5 text-xs text-muted-foreground w-fit">
              <Loader2 className="size-3.5 animate-spin" />
              <span>Checking city data…</span>
            </div>
          ) : null}
          <div ref={endRef} />
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            send(draft);
          }}
          className="border-border flex items-center gap-2 border-t pt-3"
        >
          <input
            type="text"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={`Ask about ${cityName}…`}
            className="border-input bg-background text-foreground placeholder:text-muted-foreground focus-visible:ring-ring h-10 flex-1 rounded-full border px-4 text-sm outline-none focus-visible:ring-2"
          />
          <Button
            type="submit"
            size="icon"
            disabled={!draft.trim() || chat.isPending}
            aria-label="Send message"
            className="h-10 w-10 shrink-0 rounded-full"
          >
            <ArrowUp className="size-4" />
          </Button>
        </form>
      </div>
    </SidePanel>
  );
}
