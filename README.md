# Multi-city digital twin

Local scaffold for the Valencia project. The web workspace reads the seeded project from FastAPI. The backend runs migrations and starts a separate PostgreSQL-backed worker.

## Start locally

With Docker and Docker Compose running:

```sh
docker compose up --build -d --wait
```

Open [localhost:5173](http://localhost:5173). The web server proxies the backend at [/api/v1/projects](http://localhost:5173/api/v1/projects). Only the local web port is published. Override it with `WEB_PORT` in an optional local `.env` file. The development database image uses x86 emulation on Apple Silicon.

To stop the stack and keep local data, run `docker compose down`. Inspect startup with `docker compose ps -a` or `docker compose logs migrate api worker`.

The scaffold seeds Valencia without a PangeAI login. Shared examples live in [contracts/examples/](contracts/examples/). The raw assets and receipts used by future import jobs are listed in [the fixture manifest](contracts/examples/valencia-fixture.json).

## Check changes

```sh
uv run --project backend --locked pytest backend/tests
npm --prefix web ci
npm --prefix web run build
```

[Architecture](ARCHITECTURE.md) · [Plain-language diagrams](docs/HOW_IT_WORKS.md) · [Implementation plan](docs/superpowers/plans/2026-12-05-multi-city-digital-twin.md)
