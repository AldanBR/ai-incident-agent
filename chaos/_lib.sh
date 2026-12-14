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

# json_escape STRING: escape for a JSON string body; control characters become spaces.
json_escape() {
  local s="${1//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '%s' "$s" | tr '\000-\037' ' '
}

# record_change TYPE COMPONENT SUMMARY
# Pushes a change event to Loki ({job="changes"}) so the agent can correlate
# incidents with what changed. Runs curl inside the loadgen container, so the
# host needs nothing but Docker. Best effort: never fails the caller.
record_change() {
  local type="$1" component="$2" summary="$3" actor="${CHANGE_ACTOR:-$(basename "$0")}"
  if [[ ! "$component" =~ ^[a-z0-9][a-z0-9_-]{0,39}$ || ! "$type" =~ ^[a-z_]{1,30}$ ]]; then
    log "warning: not recording change: invalid type or component"
    return 0
  fi
  local event line body
  event=$(printf '{"type":"%s","component":"%s","summary":"%s","actor":"%s"}' \
    "$type" "$component" "$(json_escape "$summary")" "$(json_escape "$actor")")
  # The event is itself a JSON string inside the push payload, so escape it once more.
  line=$(json_escape "$event")
  body=$(printf '{"streams":[{"stream":{"job":"changes","service":"demo-app","component":"%s"},"values":[["%s","%s"]]}]}' \
    "$component" "$(date +%s)000000000" "$line")
  if compose exec -T loadgen curl -fsS -o /dev/null -X POST -H 'Content-Type: application/json' \
      --data "$body" http://loki:3100/loki/api/v1/push; then
    log "recorded change: [$type] $component: $summary"
  else
    log "warning: could not record change event in Loki"
  fi
}
