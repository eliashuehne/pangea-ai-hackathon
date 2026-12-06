#!/bin/sh
# Job-started hook of the oc GitHub runner. Runs every job only for main, so a
# workflow edited on another branch cannot run code on this server.
if [ "${GITHUB_REF:-}" != "refs/heads/main" ]; then
  echo "oc runner: refusing job for ${GITHUB_REF:-unknown ref}; only refs/heads/main may run here" >&2
  exit 1
fi
