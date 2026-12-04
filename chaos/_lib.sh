#!/usr/bin/env bash
# Shared helpers for chaos scripts. Sourced, not executed.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export REPO_ROOT

compose() {
  docker compose --project-directory "$REPO_ROOT" -f "$REPO_ROOT/docker-compose.yml" "$@"
}

log() {
  printf '[chaos] %s\n' "$*" >&2
}

require_running() {
  local service="$1"
  if ! compose ps --status running --services | grep -qx "$service"; then
    log "service '$service' is not running. Start the stack first: make up"
    exit 1
  fi
}
