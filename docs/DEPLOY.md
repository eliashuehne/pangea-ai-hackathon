# Hosted deploy on the oc server

Every push to `main` runs the checks on a GitHub-hosted runner and then deploys to the oc server (Oracle ARM VM, 2 cores, 11 GiB RAM). Pull requests only run the checks.

The deploy job runs on a self-hosted runner on that server. The runner runs as the system user `deploy`, which is in the `docker` group and has no sudo. It copies the checkout to `/srv/pangea-twin/app` and runs:

```sh
docker compose -p pangea-twin -f compose.yaml -f compose.prod.yaml --env-file /srv/pangea-twin/.env up -d --build --wait
```

`compose.prod.yaml` swaps the Vite dev server for the static build behind nginx, adds restart policies and publishes the web port on `127.0.0.1:8080` only. Tailscale serve puts it on https://oracle-arm-vm.tailf637f4.ts.net (tailnet only for now). The database and the API have no published ports.

## Database migrations

The database on the server keeps its data across deploys, so every change to it is a migration that runs once per database. The one-shot `migrate` service (`python -m twin_api.init_db`) runs on every start, holding a Postgres advisory lock:

1. Alembic schema revisions in `backend/alembic/versions/` (`upgrade heads`).
2. Data migrations in `backend/twin_api/data_migrations/`, in id order. Each one that finishes is recorded in the `data_migrations` table and never runs again.

A data migration is a module `d<NNNN>_<what>.py` with a docstring (its first line is the description) and `upgrade(engine)`. It must be idempotent, because it is recorded only after it returns. It raises when it cannot finish: `migrate` then exits non-zero, the API and worker keep their previous containers and the deploy job fails. Raising `Skip` leaves it pending without failing, for example when a setting turns it off. Never edit a migration after it is merged; add a new one. To refresh data that an earlier migration copied (for example changed files in `data/city/`), write a new migration that replaces it.

The current data migrations create the Valencia project, replay its import from `data/calllog.jsonl` into revision 1 (skipped while `TWIN_SEED=0`) and copy `data/city/valencia` into PostGIS.

The `check` job runs the backend tests against a fresh PostGIS service, so every PR runs all migrations from an empty database.

### Backups

Before each deploy the workflow dumps the running database to `/srv/pangea-twin/backups/twin-<UTC time>-<commit>.dump` (custom format, directory mode 700, newest 14 kept). To restore one on the server:

```sh
sudo -u deploy docker compose -p pangea-twin stop api worker
sudo -u deploy sh -c 'docker exec -i pangea-twin-db-1 pg_restore -U twin -d twin --clean --if-exists < /srv/pangea-twin/backups/<file>.dump'
sudo -u deploy docker compose -p pangea-twin start api worker
```

## Credentials

- GitHub holds no secrets for the deploy. The runner authenticates with its own credentials in `/home/deploy/actions-runner`, created from a one-time registration token.
- The database password and any PangeAI credentials live in `/srv/pangea-twin/.env` on the server (owner `deploy`, mode 600). The api and worker containers read that file. To add a credential, ssh in and edit the file, then rerun the workflow or `docker compose ... up -d`.
- Don't print the env file in workflow steps, and don't add PangeAI credentials as GitHub secrets.
- The self-hosted runner only gets jobs that ask for the `oc` label. Anyone with push access can still write a workflow that does, and a job there can control Docker on the server, which is root-equivalent. So only people we trust should have write access to this repo.
- Before the site goes public (Tailscale Funnel), any endpoint that starts PangeAI calls or writes data needs auth. Right now the API only has read endpoints.

## Useful commands on the server

```sh
sudo -u deploy docker compose -p pangea-twin ls
sudo -u deploy docker logs pangea-twin-api-1 --tail 50
systemctl status 'actions.runner.*'
```
