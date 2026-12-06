// The bar of the flight: play and pause, previous and next scene, one segment per scene, the time.
// Fixed ids for recorders and tests: #tour-play, #tour-prev, #tour-next, #tour-restart, #tour-scene-<id>.

import { Pause, Play, RotateCcw, SkipBack, SkipForward } from "lucide-react";
import { useEffect, useRef, type MouseEvent } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { clock, type TourEngine, type TourState } from "./engine";
import { tourOf, useTourState } from "./tours";

function label(state: TourState, count: number) {
  if (state.phase === "idle") return "Space starts the flight";
  if (state.phase === "run" && state.holding) return state.index >= count - 1 && !state.single ? "Finished" : "Holding";
  if (state.phase === "run") return "Playing";
  return state.userMoved ? "Paused by hand, Space continues" : "Paused";
}

function Bar({ tour }: { tour: TourEngine }) {
  const state = useTourState(tour);
  const fills = useRef<(HTMLElement | null)[]>([]);
  const time = useRef<HTMLSpanElement>(null);

  // What moves every frame is written straight into the elements; the component does not re-render for it.
  useEffect(() => {
    let second = -1;
    const draw = () => {
      const now = tour.state();
      const scene = now.index >= 0 ? tour.scenes[now.index] : null;
      fills.current.forEach((el, i) => {
        if (!el) return;
        const share = !scene || i > now.index ? 0 : i < now.index ? 1 : Math.min(1, now.scene_t / scene.duration_s);
        el.style.transform = `scaleX(${share})`;
      });
      const s = Math.floor(now.total_t);
      if (s !== second && time.current) {
        second = s;
        time.current.textContent = `${clock(s)} / ${clock(tour.total_s)}`;
      }
    };
    draw();
    return tour.onFrame(draw);
  }, [tour]);

  // Keep the keyboard on the page, so Space does not press the button again.
  const press = (act: () => void) => (e: MouseEvent<HTMLElement>) => {
    e.currentTarget.blur();
    act();
  };
  const scene = state.index >= 0 ? tour.scenes[state.index] : null;
  const playing = state.phase === "run" && !state.holding;

  return (
    <div className="pointer-events-none absolute right-0 bottom-14 left-0 z-10 flex justify-center px-4 md:right-96 md:left-84">
      <div className="border-border/70 bg-background/92 pointer-events-auto flex w-[min(42rem,100%)] items-center gap-1 rounded-xl border px-2 py-1.5 shadow-lg">
        <Button id="tour-play" variant="ghost" size="icon-sm" aria-label="Play or pause the flight" onClick={press(tour.toggle)}>
          {playing ? <Pause /> : <Play />}
        </Button>
        <Button id="tour-prev" variant="ghost" size="icon-sm" aria-label="Previous scene" onClick={press(tour.prev)}>
          <SkipBack />
        </Button>
        <Button id="tour-next" variant="ghost" size="icon-sm" aria-label="Next scene" onClick={press(tour.next)}>
          <SkipForward />
        </Button>
        <div className="mx-2 min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3 text-xs">
            <span className="truncate">
              <span className="font-medium">{scene ? (scene.title ?? scene.id) : "Flight"}</span>
              <span className="text-muted-foreground">{` · ${label(state, tour.scenes.length)}`}</span>
            </span>
            <span ref={time} className="text-muted-foreground shrink-0 tabular-nums" />
          </div>
          <div className="mt-1 flex h-3 items-center gap-0.5">
            {tour.scenes.map((s, i) => (
              <button
                key={s.id}
                id={`tour-scene-${s.id}`}
                type="button"
                title={s.title ?? s.id}
                aria-label={`Go to scene: ${s.title ?? s.id}`}
                onClick={press(() => tour.go(i))}
                style={{ flex: `${s.duration_s} 1 0` }}
                className={cn("bg-foreground/15 relative h-1 min-w-0.5 cursor-pointer overflow-hidden rounded-full hover:h-2", i > 0 && s.chapter !== tour.scenes[i - 1].chapter && "ml-1")}
              >
                <i
                  ref={(el) => {
                    fills.current[i] = el;
                  }}
                  className="bg-foreground/70 absolute inset-0 origin-left scale-x-0"
                />
              </button>
            ))}
          </div>
        </div>
        <Button id="tour-restart" variant="ghost" size="icon-sm" aria-label="Back to the first frame" onClick={press(tour.restart)}>
          <RotateCcw />
        </Button>
      </div>
    </div>
  );
}

export function TourBar({ project }: { project: string }) {
  const tour = tourOf(project);
  return tour ? <Bar tour={tour} /> : null;
}
