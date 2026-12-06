# web: rules for agents

The root [AGENTS.md](../AGENTS.md) and [docs/decisions.md](../docs/decisions.md) apply first. This is the only frontend. Do not start a second one. What the twin screen shows follows [docs/twin-design.md](../docs/twin-design.md); read it before you change anything under `src/twin/`.

## What lives where

| Folder | What it holds |
|---|---|
| `src/app/` | The app shell: routes (`routes/`), layout, and the typed API client and TanStack Query hooks (`api/`). |
| `src/components/ui/` | shadcn/ui components. Add new ones through the shadcn MCP server or `npx shadcn@latest add`, not from memory. |
| `src/lib/` | Small helpers (`utils.ts`, the system-following theme in `theme.ts`). |
| `src/twin/` | The 3D twin in React Three Fiber. `core/` is the contract for state, clock, camera and numbers (read `core/README.md`). `layers/` holds the hazard and plan layers, `world/` holds the base worlds (generated city, optional Photoreal), and `scene/` holds the meshes, water, sky and agents. |

## Rules

- Every layer, number and receipt comes from the API through `src/app/api/` or `src/twin/api.ts`. Never import files from `data/`, `plan/`, `systems/`, `features/` or `network/`.
- UI uses shadcn/ui, Tailwind CSS v4 and lucide-react. Forms use react-hook-form with zod, toasts use Sonner, routes use React Router. Do not add another component library, CSS framework or state library.
- The theme follows the system setting. Use the Tailwind theme tokens, not fixed colours, so light and dark both work. The 3D scene is the exception: it starts by day in the model look whatever the system setting is.
- The twin has one surface: one bar and one statement (`src/twin/surface/`, mounted through `src/twin/core/surface.ts`). Do not add a panel, a header, a floating card, a permanent legend or a heads-up display to the twin. A new control is a `controls` entry of a layer and shows in the bar or the menu by itself; a new part of the surface goes into `src/twin/surface/`. No new `.tsx` file directly in `src/twin/`. The header, the left card and the footer in `src/twin/Twin.tsx` are what the scene had before the surface; they get no additions.
- Colours and forms of worst cases, the plan and the network come from `src/twin/e1/code.ts`. No layer and no surface part defines its own. Nothing in the twin pulses or blinks.
- Rendering uses three.js through React Three Fiber and drei. Do not add deck.gl, MapLibre or a paid tile source. The Photoreal world stays optional and hidden without `VITE_CESIUM_ION_TOKEN`.
- A new twin layer is a folder `src/twin/layers/<id>/` whose `index.tsx` default-exports a `LayerDef`; `layers/registry.ts` finds it, so `Twin.tsx` does not change. It reads the shared store in `core/`. It does not keep its own clock or camera.
- A number shown in the twin carries its register id, so the evidence panel can show its receipt.
- Libraries come from npm through `package.json`. Nothing is vendored.

## Checks before you push

`npm --prefix web run build` (type check and build). After the PR is deployed, check the screen on the live app.
