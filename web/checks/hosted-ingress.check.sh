#!/usr/bin/env bash
# Run from a Docker-enabled workstation. This uses only a disposable upstream.
set -euo pipefail

web_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
network="hosted-ingress-check-${scratch##*.}"
image=nginx:1.29-alpine

cleanup() {
  docker rm -f "$network-web" "$network-api" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  rm "$scratch/upstream.conf"
  rmdir "$scratch"
}
trap cleanup EXIT

cat > "$scratch/upstream.conf" <<'NGINX'
server {
    listen 8000;
    location / { return 200 "disposable API\n"; }
}
NGINX

docker network create "$network" >/dev/null
docker run -d --name "$network-api" --network "$network" --network-alias api \
  -v "$scratch/upstream.conf:/etc/nginx/conf.d/default.conf:ro" "$image" >/dev/null
docker run -d --name "$network-web" --network "$network" \
  -v "$web_dir/nginx.conf:/etc/nginx/conf.d/default.conf:ro" \
  -p 127.0.0.1::80 -p 127.0.0.1::8082 "$image" >/dev/null

team="http://$(docker port "$network-web" 80/tcp)"
judge="http://$(docker port "$network-web" 8082/tcp)"
curl -fsS --retry 5 --retry-connrefused --retry-delay 1 --max-time 5 "$team/healthz" >/dev/null
curl -fsS --retry 3 --retry-connrefused --retry-delay 1 --max-time 5 "$judge/healthz" >/dev/null

expect_status() {
  local expected=$1 method=$2 url=$3 actual
  actual=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' -X "$method" "$url")
  if [[ "$actual" != "$expected" ]]; then
    echo "Expected $expected, got $actual for $method $url" >&2
    return 1
  fi
}

expect_status 200 GET "$judge/api/v1/projects/valencia/numbers"
expect_status 200 POST "$judge/api/v1/projects/valencia/impact/evaluate"
expect_status 200 POST "$judge/api/v1/projects/valencia/impact/optimize"
expect_status 403 POST "$judge/api/v1/projects"
expect_status 403 POST "$judge/api/v1/projects/valencia/locate"
expect_status 403 POST "$judge/api/v1/projects/valencia/imports"
expect_status 403 POST "$judge/api/v1/projects/valencia/refs"
expect_status 403 POST "$judge/api/v1/projects/valencia/commits"
expect_status 403 PATCH "$judge/api/v1/projects/valencia"
expect_status 403 DELETE "$judge/api/v1/projects/valencia"
expect_status 403 GET "$judge/api/v1/admin/overview"
expect_status 403 DELETE "$judge/api/v1/admin/projects/valencia"
expect_status 403 POST "$judge/api/v1/admin/storage/cleanup"
expect_status 200 POST "$team/api/v1/projects"
expect_status 200 GET "$team/api/v1/admin/overview"
expect_status 200 PATCH "$team/api/v1/projects/valencia"
expect_status 200 DELETE "$team/api/v1/projects/valencia"
echo "Judge and team ingress checks passed."
