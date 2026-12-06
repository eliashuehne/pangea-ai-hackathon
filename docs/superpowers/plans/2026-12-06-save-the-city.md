# Save the city Implementation Plan

> **For agentic workers:** Use subagent-driven development with independent worktrees and an integrated test pass.

**Goal:** From a stored baseline, explain what its data supports, generate a draft plan, and replay each supported change in the twin.

**Architecture:** The inventory is shared by a read-only data page and the LangGraph worker. The worker pins the baseline, publishes evaluated changes to proposal history, and exposes an API-backed flight. The 3D view uses the existing surface and player.

**Tech Stack:** FastAPI, Procrastinate, PostGIS, Python LangGraph, NVIDIA NIM, React, React Three Fiber.

**Spec:** [Save the city design](../specs/2026-12-06-save-the-city-design.md).

## Global constraints

Use stored data and receipts. Use the same workflow for Valencia and Karachi. Keep the baseline and authenticated model credentials server-side. Preserve the design system and authored flight. Missing inputs and unimplemented evaluators are distinct.

## Review focus

- Available line geometry with incomplete reliability attributes.
- Missing hazard coverage and measured zero are different.
- Duplicate start and worker restart preserve proposal history.
- Generated flight reopens at the pinned proposal and does not affect the authored flight.
- València and Karachi use their own layers and resolutions.

## Task 1 · City inventory

- [x] Create `twin_api/save_city/readiness.py` exposing `inspect_city(source, project_id, *, revision=None) -> dict | None`. Register stable step keys and inspect actual stored layer/grid metadata. Return catalogue and per-output readiness.
- [x] Verify different city coverage, absent data and partial attributes without writes.

## Task 2 · Automation

- [x] Build worker and API in `twin_api/save_city/`, project router registration in `projects_api.py`, and background task registration in `jobs.py`. Wire LangGraph to bounded evaluators and an optional server-side NIM planner. Pin revision and store stages and manifest.
- [x] Verify readiness, duplicate start, published result and workflow fallback without a model key.

## Task 3 · App and twin

- [x] Add the project data route using existing data UI. Read shared readiness results, link dataset sources, and expose Save the city and job progress through the existing surface.
- [x] Replay manifest scenes in the existing twin and show proposal overlays, captions and evidence. Verify build and compare Today and Plan.

## Task 4 · Domain checks and integration

- [x] Implement generic deterministic housing, flood-network, transmission and parks evaluators using the existing engines, only reporting capabilities with sufficient inputs.
- [x] Run targeted tests, both installed-city checks, and the integrated frontend smoke test.

## Implementation notes

The first release evaluates housing, roads and bridges, transmission exposure, park access, and hazard stress. The remaining capabilities show data requirements and evaluator availability. The model orders eligible work, and the deterministic evaluators choose the changes. A run can publish a draft with open constraints and labels it accordingly. A transmission scene describes a hardening candidate until an evaluator can check a reroute.

Valencia and Karachi use the same worker and stored data interfaces. Local queue runs on the two baselines completed with live NVIDIA NIM calls. New model launches use team access, and saved flights use project viewing access.
