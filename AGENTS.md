# Rules for the team's coding agents

These rules apply to every coding agent that works in this repo for Elias, Johannes or Peter (Claude Code, Codex or any other). They make sure that no two agents build the same thing and that everyone can see who works on what.

## Start of every session

- Run `python3 scripts/workboard.py`. It lists open PRs with person, branch, folders and last activity, pushed branches without a PR, folders touched by two PRs, and the next sync. Claude Code gets the workboard at session start and the changes at most every 20 minutes through the hooks in `.claude/settings.json`. Codex and other agents run it themselves at session start, before creating files and at least every 30 minutes.
- If the workboard shows that someone already works on your task or folder, do not build a second version. Tell your person and wait for their decision.

## Claim work before editing

1. **Scan.** Check the [shared GitHub board](https://github.com/users/eliashuehne/projects/1/views/2), open issues, and open PRs for overlapping work. Use the existing workboard report to check branches and files. If Projects access is unavailable, check issues and PRs directly and record the claim on the issue.
2. **Claim.** Use one issue per task. Assign it to your GitHub account and move the card to **In Progress** when the board is available. Post your agent or session ID, branch name, and expected files in the issue so sessions sharing a GitHub account can tell their claims apart.
3. **Recheck.** Confirm your claim before editing. If claims overlap, the first active posted claim keeps the task. Pick a different issue or agree on a file split with the other session before editing shared files.
4. **Hand off.** Link the PR with `Closes #123` using the actual issue number. Move the card to **PR Open** when the PR is ready and **Done** after merge. If you stop early, post a handoff and release the claim.

## One task: one worktree, one branch, one draft PR

- Every writing session works in its own worktree on a branch of the same name: `git worktree add .claude/worktrees/<name> -b <name> origin/main`. Never write in the main checkout or in another session's worktree. `.claude/worktrees/` must be git-ignored: if `git check-ignore -q .claude/worktrees/x` fails, add the line `.claude/worktrees/` to `.git/info/exclude`.
- Open a draft PR against `main` right after the first commit (a sub-task targets its parent branch). Title: `[WIP] <task> (<responsible person>)`. The description states goal, folders and files, status and next step. Keep it current.
- Before you create a file or folder, check the workboard. A folder in someone else's open PR belongs to that PR until it is merged. Ask its person before you change it.
- Commit in small steps. Push your own branch after every commit, at least every 30 minutes. Pushing your own branch needs no further approval.
- No session merges into `main`. When the work is done, set the PR to "Ready for review"; Elias, Johannes or Elias's PR review session merges. The review session may rewrite a PR to fit the architecture below before it merges. Never force-push a branch that someone else works on, and never rewrite `main`.

## Sync

- Syncs, Pacific time: Saturday 18:00 and 21:00; Sunday 00:00, 02:00, 07:00 and 10:00; submission Sunday 13:00.
- Before every sync, and whenever the workboard reports that `main` moved: `git fetch origin && git merge origin/main`, resolve conflicts, run the checks, push.
- At every sync, update the PR description and report to your person in this form:

  ```
  STATUS <branch> PR #<n> <HH:MM> PT
  Done: <results, with file paths>
  Next: <next result and when it will be ready>
  Blocked: <what you need from whom, or "nothing">
  ```

- A sync briefing sent to a session uses the form below. The session merges `origin/main`, follows changed tasks and replies with STATUS within 10 minutes.

  ```
  SYNC <HH:MM> PT. Next sync <HH:MM> PT.
  Decisions: <decisions that affect this session, or "none">
  main: <commit>. Merge it now.
  Your task: <task> (<person>), PR #<n>. <unchanged | changed: ...>
  Taken by others: <folder or task: person, PR>. Do not touch.
  Due by next sync: <concrete result>
  ```

## Architecture (binding for every PR)

Elias decided the architecture on 2026-12-05. Johannes decided the design of the twin screen on the same day ([docs/twin-design.md](docs/twin-design.md)). A PR that does not fit them is rewritten before it is merged. Read [ARCHITECTURE.md](ARCHITECTURE.md) first. Every decision has one line in [docs/decisions.md](docs/decisions.md). The folders `backend/twin_api/`, `web/` and `contracts/` have their own AGENTS.md with the shared modules to reuse; read the one for the folder you change.

- **One web app.** The viewer lives in `web/` (React 19, TypeScript, Vite). Libraries come from npm through `web/package.json`; nothing is vendored. Do not start a second frontend folder or a separate static server.
- **The live app is the target.** Elias decided on 2026-12-06: the team codes against the deployed app at https://oracle-arm-vm.tailf637f4.ts.net (tailnet only), which runs `main` from the root `compose.yaml` (see [docs/DEPLOY.md](docs/DEPLOY.md)). Rendering, the twin and every other screen go into `web/`; data ingestion, the import pipeline (`backend/twin_api/workflow/`), layers and numbers go into `backend/twin_api/` and reach the browser through the API. Work in `twin/`, `design-study/` or another folder counts only once it is ported into `web/` and the backend. After your PR is merged and deployed, check the result on the live app.
- **Design system: shadcn/ui.** Elias decided on 2026-12-06: shadcn/ui components (Radix) in `web/src/components/ui/`, Tailwind CSS v4, lucide-react icons, Sonner toasts, react-hook-form with zod for forms, TanStack Query for API calls and job polling, React Router for routes. The theme of the app pages follows the system setting. The 3D twin route (`/projects/:id/twin`) renders full-bleed without page chrome; what shows over its canvas is set by the twin design rules below, not by floating panels. Do not add another component library or CSS framework.
- **Project workflow.** Projects are created in the web app and filled by the worker: `POST /api/v1/projects` defers a Procrastinate job that runs find_place and check_city, then an import job runs the exports of `backend/twin_api/workflow/recipe.py` and publishes one immutable revision in PostGIS. See [docs/project-workflow.md](docs/project-workflow.md). Worker PangeAI calls go through `scripts/calllog.py` (receipts with real call ids); the worker's OAuth token lives only on the server's private `pangeai-auth` volume.
- **Twin design: one bar, a light model city, one palette.** Johannes decided on 2026-12-05 in the design sessions; according to Johannes, Elias agreed the same day that the twin screen follows these rules where they differ from the design system. The rules are in [docs/twin-design.md](docs/twin-design.md); read it before you change anything the twin shows. In short: the twin starts by day in the model city (look `model` in `web/src/twin/look.ts`), and the aerial photo, the photoreal look and the Google tiles are switches. The only persistent surface is one bar and one statement, mounted through `web/src/twin/core/surface.ts`; everything else opens on a click and closes again, and the start screen has 30 words at most. Worst cases, plan and network take their colours and forms from `web/src/twin/e1/code.ts`, one hue per subject. Nothing pulses or blinks. A PR that adds a panel, a header, a permanent legend or other persistent text, a colour outside the palette, a dark start state or a second surface is rewritten before it is merged. Only Johannes changes these rules; a PR that needs an exception says so in its description and waits for his answer. `backend/tests/test_twin_design.py` checks the palette and that no new screen component appears beside the surface.
- **Renderer: three.js through React Three Fiber.** Elias decided on 2026-12-06. The twin is one R3F scene in `web/` that looks like a professionally rendered real city: buildings, roads, trees and water generated from OpenStreetMap by the backend and served through the API; cars and people are real CC0 models from tevy.dev, checked into `web/public/agents/` (`manifest.json` lists source, version, sha256 and licence), animated along the OSM road and sidewalk graph with GPU instancing; soft shadows, SSAO, sky and sun, bloom, and a water shader for the worst-case floods. The generated city has two looks: the model city, which is the default (twin design rules above), and the photoreal look behind a switch. Everything is free: no paid tiles and no deck.gl or MapLibre, and the twin runs without any API key. One exception, decided by Elias on 2026-12-06: an optional Photoreal switch may stream Google Photorealistic 3D Tiles through a free Cesium ion token (`VITE_CESIUM_ION_TOKEN` in `web/.env`, never committed). Without the token the switch is hidden and nothing changes. Elias decided later the same day that the worst cases and the proposal may also play on the tiles (flood water on real terrain, zones and districts tinted, freed land flattened); the generated city stays the default. Google's credits stay visible, also in the film; no number comes from the tiles. Hazard and plan logic from the earlier `twin/` work is kept and ported into R3F components; `twin/` and its vendored libraries are not merged.
- **The viewer only talks to the API.** The browser gets every layer, number and receipt from FastAPI (`/api/v1/...`). It never reads files from `data/`, `plan/` or `systems/` directly.
- **One data source behind the API.** The backend reads data through one data-source interface in `backend/twin_api/`. It has two implementations: fixture files checked into the repo, and PostGIS. A setting chooses which one runs. New data gets added to both, or to the fixture source with a PostGIS follow-up noted in the PR.
- **Analysis code lives in the backend package.** Computations that produce sites, exposure or numbers go in a module under `backend/twin_api/` (Python 3.12, managed with uv) so the API, the worker and the command line share one implementation. `scripts/` keeps only the call-log hook and one-off tools; do not add new analysis scripts there, and do not copy exposure math between files.
- **Contracts.** Every API payload has an example in `contracts/examples/` and a Pydantic model in the backend. Change the example in the same PR as the model.
- **Receipts.** Every number shown has a `call_id` from `data/calllog.jsonl`. PangeAI calls made by backend code (worker, CLI) write to the same call log through `scripts/calllog.py`; a derived number lists the call ids of all its inputs.
- **Run and check.** Everything runs from the root `compose.yaml`. Before you push, run the checks in the README: `uv run --project backend --locked pytest backend/tests` and `npm --prefix web run build`. The backend tests include guardrails: no new top-level folder, no new file in `scripts/`, every link and repo path in the architecture docs exists, the register check has 0 errors, the plan check passes, and the twin keeps its design rules (palette, no new screen component beside the surface). CI also runs ruff for Python errors.
- **Database changes go through migrations.** Every push to `main` deploys to the oc server, whose database keeps its data between deploys. Change the schema with a new Alembic revision in `backend/alembic/versions/` (next free number, `down_revision` set to the current head). Change data that every database needs (seeding a project, backfills, copying checked-in files into PostGIS, fixes to existing rows) with a new data migration `backend/twin_api/data_migrations/d<NNNN>_<what>.py`: a docstring and `upgrade(engine)`, idempotent, raising when it cannot finish. The `migrate` service runs both on every start, after a backup of the server database. Never seed or rewrite data when the API or worker starts, and never edit a migration that is on `main`; write a new one. Details: [docs/DEPLOY.md](docs/DEPLOY.md#database-migrations).

## Data, numbers and writing

- `scripts/calllog.py` logs every PangeAI toolkit call in `data/calllog.jsonl`. Claude Code does this through the hook in `.claude/settings.json`; without the hook, run `python3 -I scripts/calllog.py sync <session transcript .jsonl>` before you commit. The log merges by union (`.gitattributes`). Do not edit or reorder its lines.
- Every number in the twin, the README or the film needs a `call_id` from the call log. Read numbers from `data/numbers.json`. Write the numbers of your area to `data/numbers.d/<area>.json`; `data/numbers.json` is built from these fragments and is not edited by hand.
- Writing style: no em dash (U+2014); no slogans, punchlines or three-part lists for rhythm. Each sentence states what is the case: who, what, how much, from which source.

## Film (demoreel)

- Never commit audio files from demoreel. Its library tracks may be used only inside videos made with the plugin and may not be shared as audio files (plugin README). `pangeai-video/music/` is git-ignored at any depth.
- Start demoreel recordings with `CHROME_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`. Without it, demoreel records in a headless browser that renders WebGL in software: about 158 seconds per film second in the team's test on 5 December, against about 10 seconds with Chrome and the graphics card.

## MCP servers

The shared `.mcp.json` registers these servers for every Claude Code session in this repo. Claude Code asks once per person to approve project servers.

- `pangeai`: the PangeAI toolkit. Its calls are logged by the PostToolUse hook in `.claude/settings.json`.
- `shadcn`: the official shadcn/ui server (`npx shadcn@latest mcp`). Agents browse and add components through it instead of writing them from memory. It searches the registries without setup; installing into the app needs `web/components.json` from the shadcn init.
- `context7`: current library docs (React Three Fiber, drei, Tailwind v4, FastAPI, Procrastinate). It runs without a key at a lower rate limit. With a free key from context7.com, add it at user scope instead of committing it: `claude mcp add --scope user --transport http --header "Authorization: Bearer <key>" context7 https://mcp.context7.com/mcp`.
- `playwright`: Microsoft's browser server (`npx @playwright/mcp@latest`). Agents open the web app, click through flows and screenshot the twin.
- `postgres`: Postgres MCP Pro in restricted mode: read-only transactions with a time limit. It runs from a pinned commit of the GitHub repo, because the PyPI releases do not install (0.3.0 pins a pglast version that is gone, and uvx falls back to 0.1.0, which crashes with mcp 2.x). Restricted mode also rejects any function outside its allowlist, and that list has no PostGIS `ST_*` functions. It lists schemas, tables, indexes and plans, and runs plain SELECTs. For spatial queries use `docker compose exec db psql -U twin twin`. It connects to the compose PostGIS on `127.0.0.1:55432` (the `db` service publishes it on loopback only). Set `TWIN_DB_PORT` to move the port, and `TWIN_MCP_DATABASE_URI` to point the server at another database. Never commit a connection string with a real password.

Requirements: Node with `npx`, and `uv` for `uvx`. CodeGraph is registered per person at user scope, not here.

## superpowers

- Worktree directory: `.claude/worktrees/`. In `finishing-a-development-branch`, choose "Push and create a Pull Request", never the local merge into `main`. The draft PR exists already, so push and run `gh pr ready <number>` instead of creating a second PR. Plans stay in `docs/superpowers/plans/`; link the plan in the PR description.
