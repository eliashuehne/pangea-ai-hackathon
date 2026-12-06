// Page script for the city takes from above: on the page clock the recorder owns, all zones at 0.5 s, the plan at 1.8 s.
setTimeout(() => window.twin.set({ on: { river: true, coast: true, fire: true, landslide: true, liquefaction: true } }), 500);
setTimeout(() => window.twin.set({ mode: "plan" }), 1800);
