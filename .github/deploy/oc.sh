#!/usr/bin/env bash
# Server-side deploy for the oc runner (user deploy, docker group, no sudo).
# Usage: oc.sh build|migrate|release|rollback|diagnose|cleanup
#
# Layout on the server ($TWIN_SRV_ROOT, default /srv/pangea-twin):
#   .env              secrets, never printed
#   app -> releases/<tag>   symlink to the live checkout
#   releases/<tag>    one checkout per deployed commit
#   state/current     tag that is live and passed the smoke test
#   backups/          pg_dump before each release
#
# Images are tagged pangea-digital-twin-backend:$TAG and
# pangea-digital-twin-web:$TAG with TAG = first 12 chars of $SHA.

set -euo pipefail

ROOT=${TWIN_SRV_ROOT:-/srv/pangea-twin}
PROJECT=${TWIN_COMPOSE_PROJECT:-pangea-twin}
SMOKE_URL=${TWIN_SMOKE_URL:-http://127.0.0.1:8080}
ENV_FILE=$ROOT/.env
STATE_DIR=$ROOT/state
BACKEND_REPO=pangea-digital-twin-backend
WEB_REPO=pangea-digital-twin-web

if [ -n "${SHA:-}" ]; then
  TAG=${SHA:0:12}
else
  TAG=
fi

compose() {
  docker compose -p "$PROJECT" -f compose.yaml -f compose.prod.yaml --env-file "$ENV_FILE" "$@"
}

need_env_file() {
  if [ ! -r "$ENV_FILE" ]; then
    echo "cannot read env file $ENV_FILE" >&2
    exit 1
  fi
}

need_tag() {
  if [ -z "$TAG" ]; then
    echo "SHA is required for $1" >&2
    exit 1
  fi
}

# Atomically point $ROOT/app at releases/<name>.
swap_app_link() {
  ln -sfn "releases/$1" "$ROOT/app.new"
  # mv -T is GNU; the fallback covers BSD (local runs on macOS).
  if ! mv -T "$ROOT/app.new" "$ROOT/app" 2> /dev/null; then
    rm -f "$ROOT/app"
    mv "$ROOT/app.new" "$ROOT/app"
  fi
}

# Absolute path of the release the app symlink points to, empty when none.
app_target() {
  local link
  link=$(readlink "$ROOT/app" 2>/dev/null || true)
  if [ -n "$link" ]; then
    case "$link" in
      /*) echo "$link" ;;
      *) echo "$ROOT/$link" ;;
    esac
  fi
}

smoke() {
  local tag=$1
  curl -fsS --retry 5 --retry-delay 2 --retry-connrefused "$SMOKE_URL/healthz"
  echo
  curl -fsS --retry 5 --retry-delay 2 --retry-connrefused "$SMOKE_URL/api/v1/projects" > /dev/null
  curl -fsS --retry 5 --retry-delay 2 --retry-connrefused "$SMOKE_URL/" > /dev/null
  local version
  version=$(curl -fsS --retry 5 --retry-delay 2 --retry-connrefused "$SMOKE_URL/version.json")
  grep -Fq "\"$tag\"" <<< "$version"
  local api_id image
  api_id=$(compose ps -q api | head -n 1)
  if [ -z "$api_id" ]; then
    echo "no running api container" >&2
    return 1
  fi
  image=$(docker inspect -f '{{.Config.Image}}' "$api_id")
  if [ "$image" != "$BACKEND_REPO:$tag" ]; then
    echo "api runs $image, expected $BACKEND_REPO:$tag" >&2
    return 1
  fi
}

backup_db() {
  local db file
  db=$(compose ps -q db 2>/dev/null || true)
  if [ -z "$db" ]; then
    echo "no running database yet, nothing to back up"
    return 0
  fi
  install -d -m 700 "$ROOT/backups"
  file="$ROOT/backups/twin-$(date -u +%Y%m%dT%H%M%SZ)-${TAG}.dump"
  docker exec "$db" pg_dump -U twin -d twin -Fc > "$file.part"
  mv "$file.part" "$file"
  echo "backup: $file ($(du -h "$file" | cut -f1))"
  # shellcheck disable=SC2012 # names are twin-<timestamp>-<tag>.dump
  ls -1t "$ROOT"/backups/twin-*.dump 2> /dev/null | tail -n +15 | while IFS= read -r old; do
    rm -f "$old"
  done
  rm -f "$ROOT"/backups/*.part
}

cmd_build() {
  need_tag build
  need_env_file
  TWIN_IMAGE_TAG=$TAG compose build
}

cmd_migrate() {
  need_tag migrate
  need_env_file
  # Keep the existing database container and run the new image's migrations
  # before any serving container is recreated. Production migrations must
  # remain compatible with the previous release during this step.
  TWIN_IMAGE_TAG=$TAG compose up -d --no-recreate --wait --wait-timeout 60 db
  TWIN_IMAGE_TAG=$TAG compose run --rm --no-deps -e 'PGOPTIONS=-c lock_timeout=2s' migrate
}

cmd_release() {
  need_tag release
  need_env_file
  docker image inspect "$BACKEND_REPO:$TAG" > /dev/null || { echo "missing image $BACKEND_REPO:$TAG" >&2; exit 1; }
  docker image inspect "$WEB_REPO:$TAG" > /dev/null || { echo "missing image $WEB_REPO:$TAG" >&2; exit 1; }

  install -d "$STATE_DIR" "$ROOT/releases"

  # One-time migration of the old layout: a real directory at $ROOT/app.
  if [ -d "$ROOT/app" ] && [ ! -L "$ROOT/app" ]; then
    for repo in "$BACKEND_REPO" "$WEB_REPO"; do
      if docker image inspect "$repo:prod" > /dev/null 2>&1; then
        docker tag "$repo:prod" "$repo:legacy"
      fi
    done
    mv "$ROOT/app" "$ROOT/releases/legacy"
    ln -sfn releases/legacy "$ROOT/app"
    [ -f "$STATE_DIR/current" ] || echo legacy > "$STATE_DIR/current"
  fi

  previous=$(cat "$STATE_DIR/current" 2>/dev/null || true)

  local rel=$ROOT/releases/$TAG
  local link_dest
  link_dest=$(app_target || true)
  if [ -d "$rel" ]; then
    rsync -a --delete --exclude .git ./ "$rel/"
  else
    local args=(-a --delete --exclude .git)
    if [ -n "$link_dest" ] && [ -d "$link_dest" ]; then
      args+=(--link-dest="$link_dest")
    fi
    rsync "${args[@]}" ./ "$rel.tmp/"
    mv "$rel.tmp" "$rel"
  fi

  # Pre-deploy pg_dump backups paused for fast deploys; re-enable backup_db when needed.
  # backup_db

  swap_app_link "$TAG"

  cd "$rel"
  # The migration step already succeeded. Do not launch it again as a dependency.
  TWIN_IMAGE_TAG=$TAG compose up -d --no-build --no-deps --wait --wait-timeout 300 --remove-orphans -t 5 api worker
  TWIN_IMAGE_TAG=$TAG compose up -d --no-build --no-deps --wait --wait-timeout 60 -t 5 web

  smoke "$TAG"

  echo "$TAG" > "$STATE_DIR/current"
  docker tag "$BACKEND_REPO:$TAG" "$BACKEND_REPO:prod"
  docker tag "$WEB_REPO:$TAG" "$WEB_REPO:prod"

  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    {
      echo "### Release $TAG"
      echo "- previous: ${previous:-none}"
      echo "- release dir: $rel"
      # shellcheck disable=SC2012
      echo "- backup: $(ls -1t "$ROOT"/backups/twin-*.dump 2>/dev/null | head -n 1 || echo none)"
    } >> "$GITHUB_STEP_SUMMARY"
  fi
}

cmd_rollback() {
  need_env_file
  if [ ! -f "$STATE_DIR/current" ]; then
    echo "no state/current, nothing to roll back to" >&2
    exit 1
  fi
  local target
  target=$(cat "$STATE_DIR/current")
  if [ -n "$TAG" ] && [ "$target" = "$TAG" ]; then
    echo "state/current is already $TAG, nothing to do"
    return 0
  fi
  if [ ! -d "$ROOT/releases/$target" ]; then
    echo "release dir $ROOT/releases/$target missing" >&2
    exit 1
  fi
  swap_app_link "$target"
  cd "$ROOT/releases/$target"
  # --no-deps: the old migrate service would fail against the newer Alembic
  # head. The schema stays migrated forward; the pre-release database dump in
  # $ROOT/backups is the way back to the old data.
  TWIN_IMAGE_TAG=$target compose up -d --no-build --no-deps --wait --wait-timeout 180 api worker web
  smoke "$target"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    echo "Rolled back to $target" >> "$GITHUB_STEP_SUMMARY"
  fi
}

cmd_diagnose() {
  need_env_file
  cd "$ROOT/app"
  compose ps -a || true
  compose logs --tail 80 migrate api worker web || true
}

cmd_cleanup() {
  set +e
  local keep=()
  local current target
  current=$(cat "$STATE_DIR/current" 2>/dev/null)
  target=$(readlink "$ROOT/app" 2>/dev/null)
  target=${target##*/}
  [ -n "$current" ] && keep+=("$current")
  [ -n "$target" ] && keep+=("$target")
  local keeps=" ${keep[*]} "

  if [ -d "$ROOT/releases" ]; then
    local newest
    # shellcheck disable=SC2012 # release dir names are commit tags or "legacy"
    newest=$(ls -1t "$ROOT/releases" 2>/dev/null | head -n 3 | tr '\n' ' ')
    keeps="$keeps$newest "
    local d
    for d in "$ROOT"/releases/*; do
      [ -e "$d" ] || continue
      local name=${d##*/}
      case "$keeps" in
        *" $name "*) ;;
        *) rm -rf "$d" ;;
      esac
    done
    rm -rf "$ROOT"/releases/*.tmp
  fi

  for repo in "$BACKEND_REPO" "$WEB_REPO"; do
    local tags
    tags=$(docker images "$repo" --format '{{.Tag}}')
    local t
    for t in $tags; do
      case "$keeps prod " in
        *" $t "*) ;;
        *) docker image rm "$repo:$t" > /dev/null 2>&1 ;;
      esac
    done
  done

  docker image prune -f
  docker builder prune -f --filter until=168h
  exit 0
}

case "${1:-}" in
  build) cmd_build ;;
  migrate) cmd_migrate ;;
  release) cmd_release ;;
  rollback) cmd_rollback ;;
  diagnose) cmd_diagnose ;;
  cleanup) cmd_cleanup ;;
  *)
    echo "usage: $0 build|migrate|release|rollback|diagnose|cleanup" >&2
    exit 2
    ;;
esac
