# Deployment

Every push to `main` deploys the stack to the `oc` server (an Oracle Cloud ARM VM on Elias's tailnet). The workflow is [.github/workflows/deploy.yml](../.github/workflows/deploy.yml).

## How a deploy runs

1. The `checks` job runs the README checks (backend tests, web typecheck and build) on a GitHub-hosted runner.
2. The `deploy` job runs on the self-hosted runner `oc`, as the Linux user `deploy`. It copies the checked-out commit to `/srv/pangea-twin/app/` and runs `docker compose -f compose.yaml -f compose.prod.yaml up -d --build --wait` there. Images are built on the server, so they are native arm64.
3. A smoke test requests `/` and `/api/v1/projects` through the web container.

[compose.prod.yaml](../compose.prod.yaml) changes only what production needs: the web container builds `web/Dockerfile`'s `prod` stage (the built `dist/` served by nginx, which proxies `/api` to the API), services restart on failure, and the web port is bound to `127.0.0.1:8080`. Tailscale Funnel publishes that port with HTTPS. The database and API have no published ports.

To redeploy without a new commit, run the workflow from the Actions tab (`workflow_dispatch`).

## Credentials

| Credential | Where it lives | Who can read it |
| --- | --- | --- |
| `POSTGRES_PASSWORD` and other app secrets | `/srv/pangea-twin/.env` on the server, mode 600 | user `deploy` (and root) |
| PangeAI OAuth for the worker, when it is added | same `.env`, or a file next to it mounted read-only | user `deploy` |
| Runner registration | the runner's own credentials in `/home/deploy/actions-runner` | user `deploy` |
| GitHub repository secrets | none | |

Rules:

- App secrets never go into the repo or into GitHub secrets. The server is the only place they exist, so a leaked workflow log or a fork cannot expose them. To change one, edit `/srv/pangea-twin/.env` on the server and rerun the workflow.
- The local `compose.yaml` keeps the development password `twin` as a default. Production always reads `POSTGRES_PASSWORD` from the server `.env`, and the deploy fails if it is missing.
- The runner only accepts jobs from this private repository, and the workflow only triggers on pushes to `main` and manual runs. Never add a `pull_request` trigger to a job that runs on `oc`.
- `deploy` is in the `docker` group, which is equivalent to root on the server. Anyone who can push to `main` can therefore run code on `oc`. Keep write access to the repository limited to the team, and protect `main` so changes arrive through reviewed PRs.
- The checkout step does not keep the GitHub token on disk (`persist-credentials: false`), and the copied release excludes `.git`.

## Server layout

- `/srv/pangea-twin/.env`: secrets and settings (`POSTGRES_PASSWORD`, `WEB_PORT`, `TWIN_DATA_SOURCE`).
- `/srv/pangea-twin/app/`: the deployed commit, replaced on every deploy.
- Docker volumes `pangea-digital-twin_postgres` and `pangea-digital-twin_assets`: database and files, kept across deploys.
- `/home/deploy/actions-runner`: the runner, installed as a systemd service.

Inspect the stack on the server with `sudo -u deploy docker compose -p pangea-digital-twin ps` and `... logs api worker`.
