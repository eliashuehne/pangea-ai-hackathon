# contracts: rules for agents

The root [AGENTS.md](../AGENTS.md) and [docs/decisions.md](../docs/decisions.md) apply first.

`examples/` holds one JSON example for every API payload. The frontend uses the examples as mocks, and the backend tests validate them against the Pydantic models.

## Rules

- A new or changed payload gets its example in `examples/<payload>.json` and its Pydantic model in `backend/twin_api/` in the same PR.
- Use Valencia data from the repo in examples, with real receipt ids from `data/calllog.jsonl`. Do not use invented numbers.
- File names match the payload, in kebab-case (`project-detail.json`, `city-buildings.json`).
- Keep examples small: a few features or rows are enough to show the shape.
- Do not delete an example while the API still serves its payload.
