# Hosted deploy on the oc server

Every push to `main` runs the checks on a GitHub-hosted runner and then deploys to the oc server (Oracle ARM VM, 2 cores, 11 GiB RAM). Pull requests only run the checks.

The deploy job runs on a self-hosted runner on that server. The runner runs as the system user `deploy`, which is in the `docker` group and has no sudo. It copies the checkout to `/srv/pangea-twin/app` and runs:

```sh
docker compose -p pangea-twin -f compose.yaml -f compose.prod.yaml --env-file /srv/pangea-twin/.env up -d --build --wait
```

`compose.prod.yaml` swaps the Vite dev server for the static build behind nginx, adds restart policies and publishes the web port on `127.0.0.1:8080` only. Tailscale serve puts it on https://oracle-arm-vm.tailf637f4.ts.net (tailnet only for now). The database and the API have no published ports.

## Public HTTPS

The `caddy` service in `compose.prod.yaml` serves the app on a public name with a Let's Encrypt certificate, which Caddy requests and renews itself over port 80 and keeps in the `caddy_data` volume. It needs no token or GitHub secret. It starts only when `/srv/pangea-twin/.env` contains:

```sh
COMPOSE_PROFILES=public
SITE_DOMAIN=berkeley-boys.duckdns.org
```

It also needs TCP 80 and 443 open in the Oracle security list and free on the host (k3s's bundled Traefik and its service load balancer disabled).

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
