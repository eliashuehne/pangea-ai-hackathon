# Hosted deploy on the oc server

[Back to README](../README.md) · [Documentation Hub](README.md) · [Architecture](../ARCHITECTURE.md)

Every push to `main` runs the checks on GitHub-hosted runners and then deploys to the oc server (Oracle ARM VM, 2 cores, 11 GiB RAM). Currently CI runs a minimal fast backend smoke check (`backend smoke tests`: API liveness/readiness and repo layout guardrails, with the full and PostGIS test shards paused to keep CI builds around a minute), next to the web build and the lint job. A single `checks` job gates the deploy. Pull requests and pushes to other branches start no CI; run the checks from the README locally before you push.

Two jobs run on a self-hosted runner on the oc server. The runner runs as the system user `deploy`, which is in the `docker` group and has no sudo.

- `build-oc` builds the images on the server while the checks run on GitHub. They are tagged `pangea-digital-twin-backend:<tag>` and `pangea-digital-twin-web:<tag>` with `<tag>` the first 12 characters of the commit SHA (`TWIN_IMAGE_TAG` in `compose.prod.yaml`).
- `deploy` runs `.github/deploy/oc.sh release`, which puts the checkout and the images live.

The release layout on the server:

- `/srv/pangea-twin/releases/<tag>` holds one checkout per deployed commit. New releases rsync with `--link-dest` against the live one, so unchanged files are hardlinks.
- `/srv/pangea-twin/app` is a symlink to the live release. The backend containers mount it read-only at `/app/repo`, so the files on disk always match the running image.
- `/srv/pangea-twin/state/current` holds the tag that is live and passed the smoke test.

A release does this: verify both `:<tag>` images exist, rsync the checkout into `releases/<tag>`, dump the database (see Backups), move the `app` symlink, run `docker compose -p pangea-twin -f compose.yaml -f compose.prod.yaml up -d --no-build --wait`, then smoke test `/healthz`, `/api/v1/projects` and `/` and check that the api container runs `pangea-digital-twin-backend:<tag>`. On success the script writes `state/current` and retags both images to `:prod`, so a manual `docker compose` in `/srv/pangea-twin/app` keeps working without `TWIN_IMAGE_TAG`.

The first release on a server with the old layout moves the real `/srv/pangea-twin/app` directory to `releases/legacy`, points the symlink at it and writes `legacy` to `state/current`. Running bind mounts follow the inode, so the move is safe.

If the release fails, the deploy job prints the stack state and runs `oc.sh rollback`. Rollback points `app` back at `releases/<tag>` from `state/current` and starts `api worker web` with `--no-deps`, because the old `migrate` service would fail against the newer Alembic head: the schema stays migrated forward. Rolling back data means restoring the dump taken just before the release (see Backups).

A `cleanup` step runs after every deploy. It keeps the release dirs of `state/current`, the current `app` target and the 3 newest releases, removes stale image tags on the two image repos, and prunes dangling images and builder cache older than 168 hours.

## Rolling back by hand

On the server, as `deploy`:

```sh
cd /srv/pangea-twin
ln -sfn releases/<tag> app.new && mv -T app.new app
cd releases/<tag>
TWIN_IMAGE_TAG=<tag> docker compose -p pangea-twin -f compose.yaml -f compose.prod.yaml --env-file /srv/pangea-twin/.env up -d --no-build --no-deps --wait api worker web
echo <tag> > /srv/pangea-twin/state/current
```

`compose.prod.yaml` serves the static build through nginx. It publishes two web listeners on loopback. The database and the API have no published ports.

| Host listener | Access | Tailscale target after cutover |
| --- | --- | --- |
| `127.0.0.1:8080` (`WEB_PORT`) | Full team workspace | Serve on HTTPS 8443, with tailnet policy limited to the team |
| `127.0.0.1:8082` (`JUDGE_WEB_PORT`) | Twin, evidence, and Planner evaluation and optimization | Funnel on HTTPS 443 |

Deploying the two listeners keeps the existing Tailscale routing until the deployment owner switches it. If the public Funnel currently targets port 8080, project writes remain reachable there until cutover.

### Switch the judge link to the restricted listener

After deployment, verify the judge listener on loopback and confirm that HTTPS 8443 is free and restricted to the team by tailnet policy. The [Tailscale Serve and Funnel reference](https://tailscale.com/docs/reference/tailscale-cli/serve) describes the separate listeners.

```sh
tailscale serve status
tailscale funnel status
curl -fsS http://127.0.0.1:8082/healthz
curl -fsS http://127.0.0.1:8082/api/v1/projects/valencia/numbers >/dev/null
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8080
sudo tailscale funnel --bg --https=443 http://127.0.0.1:8082
```

Use the configured host ports if they differ from the defaults above. From outside the tailnet, verify the public Valencia route and run a Planner scenario. Check that Funnel status maps the public port to the judge listener. Team members use the same hostname on HTTPS port 8443 for project edits.

## Team access: the savethecity user

Teammates manage the deployment through the SSH user `savethecity`. It runs a fixed list of commands as `deploy` and nothing else: no shell, no terminal, no port forwarding, no file transfer.

```sh
ssh savethecity@193.122.59.118 help
ssh savethecity@193.122.59.118 status
ssh savethecity@193.122.59.118 logs api 300      # api, worker, web, migrate or db; up to 2000 lines
ssh savethecity@193.122.59.118 restart worker    # api, worker or web
ssh savethecity@193.122.59.118 releases          # * marks the live release
ssh savethecity@193.122.59.118 rollback <release>
ssh savethecity@193.122.59.118 diagnose
ssh savethecity@193.122.59.118 backups
```

New releases still come only from pushes to `main`.

Access follows GitHub: sshd asks `/usr/local/libexec/savethecity-keys.sh` (AuthorizedKeysCommand, run as the system user `savethecity-keys`) for the keys, and it serves the public keys at `https://github.com/<user>.keys` of the accounts listed in `/etc/savethecity/github-users` (now Johannes-Nick and pfrohlfs-lab), cached in `/var/cache/savethecity-keys` for GitHub outages. A teammate on the list gets in by adding an SSH key to their GitHub account; Elias removes someone by deleting their line in the list and their cache file. Keys in `/home/savethecity/.ssh/authorized_keys` (owned by root) work as well.

Copies of these files live in `.github/deploy/server/`; install changes by hand. Files on the server, all owned by root: `/usr/local/libexec/savethecity` (the command list, run through the sudo rule in `/etc/sudoers.d/savethecity`), `/usr/local/bin/savethecity-ssh` (the ForceCommand) `/etc/ssh/sshd_config.d/60-savethecity.conf`, `/usr/local/libexec/savethecity-keys.sh` and `/etc/savethecity/github-users`.

The runner refuses every job whose ref is not `refs/heads/main` through the job-started hook `/usr/local/libexec/oc-runner-guard.sh` (set in `/home/deploy/actions-runner/.env`). A workflow edited on a branch or in a pull request therefore cannot run code on the server as `deploy`.

## Database migrations

The database on the server keeps its data across deploys, so every change to it is a migration that runs once per database. The one-shot `migrate` service (`python -m twin_api.init_db`) runs on every start, holding a Postgres advisory lock:

1. Alembic schema revisions in `backend/alembic/versions/` (`upgrade heads`).
2. Data migrations in `backend/twin_api/data_migrations/`, in id order. Each one that finishes is recorded in the `data_migrations` table and never runs again.

A data migration is a module `d<NNNN>_<what>.py` with a docstring (its first line is the description) and `upgrade(engine)`. It must be idempotent, because it is recorded only after it returns. It raises when it cannot finish: `migrate` then exits non-zero, `compose --wait` reports the failure, the API and worker keep their previous containers and the release step fails, which triggers the rollback. Raising `Skip` leaves it pending without failing, for example when a setting turns it off. Never edit a migration after it is merged; add a new one. To refresh data that an earlier migration copied (for example changed files in `data/city/`), write a new migration that replaces it.

The current data migrations (`d0001` to `d0011`) create the Valencia project, replay its import from `data/calllog.jsonl` into revision 1 (skipped while `TWIN_SEED=0`), copy `data/city/valencia` and fixture layers into PostGIS, record revisions in the PostGIS history, and backfill grids, network strike frames, system evidence, and city-scoped register numbers.

When the PostGIS backend test shards are enabled, they run against a fresh PostGIS service so every push to `main` tests all migrations from an empty database before it deploys.

### Backups

Before each release `oc.sh` dumps the running database to `/srv/pangea-twin/backups/twin-<UTC time>-<tag>.dump` (custom format, directory mode 700, newest 14 kept). To restore one on the server:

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
- The Settings page (`/settings`, API under `/api/v1/admin`) and `DELETE /api/v1/projects/{id}` work only on the team listener. nginx refuses `/api/v1/admin` on the judge listener, and the API refuses any request carrying `Tailscale-Funnel-Request`, the header Tailscale serve sets on Funnel traffic and strips from client requests (`backend/twin_api/admin/access.py`). This holds even while Funnel still targets port 8080.
- Route public Funnel traffic to the judge listener. Use the tailnet-only team listener for operations that write project data or start PangeAI jobs.

## Useful commands on the server

```sh
sudo -u deploy /srv/pangea-twin/app/.github/deploy/oc.sh diagnose
sudo -u deploy docker compose -p pangea-twin ls
sudo -u deploy docker logs pangea-twin-api-1 --tail 50
systemctl status 'actions.runner.*'
```
