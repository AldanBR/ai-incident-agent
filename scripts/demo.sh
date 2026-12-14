#!/usr/bin/env bash
# One-command demo: start the stack, break something, wait for the agent's diagnosis.
#   SCENARIO=nginx|phpfpm|disk (default nginx)   TIMEOUT=seconds (default 420)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# shellcheck source=chaos/_lib.sh
source "$REPO_ROOT/chaos/_lib.sh"

SCENARIO="${SCENARIO:-nginx}"
TIMEOUT="${TIMEOUT:-420}"

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

wait_for() {
  local name="$1" url="$2" deadline=$((SECONDS + 180))
  until curl -fsS -o /dev/null "$url"; do
    if (( SECONDS > deadline )); then
      echo "timed out waiting for $name ($url)" >&2
      docker compose ps >&2
      exit 1
    fi
    sleep 3
  done
  echo "  $name is up"
}

case "$SCENARIO" in
  nginx)  CHAOS=(chaos/break_nginx.sh);     UNDO=(chaos/break_nginx.sh --restore) ;;
  phpfpm) CHAOS=(chaos/saturate_phpfpm.sh); UNDO=(true) ;;
  disk)   CHAOS=(chaos/fill_disk.sh);       UNDO=(chaos/fill_disk.sh --clean) ;;
  *) echo "SCENARIO must be one of: nginx, phpfpm, disk" >&2; exit 2 ;;
esac

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "created .env from .env.example (LLM_PROVIDER=scripted: no credentials needed)"
fi

say "Starting the stack"
docker compose up -d --build

say "Waiting for services"
wait_for "demo app"     http://127.0.0.1:8080/healthz
wait_for "prometheus"   http://127.0.0.1:9090/-/ready
wait_for "alertmanager" http://127.0.0.1:9093/-/ready
wait_for "grafana"      http://127.0.0.1:3000/api/health
wait_for "agent"        http://127.0.0.1:8088/healthz

CHANGE_ACTOR=make-demo record_change deploy demo-app "demo-app stack deployed (docker compose up)"

say "Letting the baseline traffic build up (30s)"
sleep 30

since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
# shellcheck disable=SC2329  # invoked by the EXIT trap
cleanup() { "${UNDO[@]}" >/dev/null 2>&1 || true; }
trap cleanup EXIT

say "Injecting failure: $SCENARIO"
if [[ "$SCENARIO" == "phpfpm" ]]; then
  "${CHAOS[@]}" &
else
  "${CHAOS[@]}"
fi

say "Waiting up to ${TIMEOUT}s for the agent (alert 'for:' windows take ~1-2 min)"
echo "  Grafana: http://127.0.0.1:3000  Prometheus alerts: http://127.0.0.1:9090/alerts"
deadline=$((SECONDS + TIMEOUT))
while (( SECONDS < deadline )); do
  # One snapshot, grepped as a string: avoids SIGPIPE + pipefail false negatives.
  logs="$(docker compose logs --no-log-prefix --since "$since" agent 2>/dev/null || true)"
  if grep -Eq "outcome=(diagnosed|inconclusive)" <<<"$logs"; then
    say "Agent output"
    sed -n '/^=\{20,\}/,/^=\{20,\}/p' <<<"$logs"
    grep "outcome=" <<<"$logs" || true
    say "Done. Failure is being rolled back; run 'make down' when finished."
    exit 0
  fi
  sleep 5
done

echo "No diagnosis within ${TIMEOUT}s. Agent logs:" >&2
docker compose logs --since "$since" agent >&2
exit 1
