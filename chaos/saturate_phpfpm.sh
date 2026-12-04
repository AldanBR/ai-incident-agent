#!/usr/bin/env bash
# Exhaust the PHP-FPM pool (4 static workers) with slow requests.
# Expected alerts: PhpFpmSaturated, then HighLatencyP95.
# The load runs inside the loadgen container, so the host only needs Docker.
set -euo pipefail
# shellcheck source=chaos/_lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"

DURATION="${DURATION:-150}"       # seconds
CONCURRENCY="${CONCURRENCY:-16}"  # parallel clients (pool has 4 workers)
DELAY_MS="${DELAY_MS:-4000}"      # how long each request holds a worker

usage() {
  echo "usage: $0 [-h]   (env: DURATION=$DURATION CONCURRENCY=$CONCURRENCY DELAY_MS=$DELAY_MS)"
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then usage; exit 0; fi
for v in DURATION CONCURRENCY DELAY_MS; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { log "$v must be a positive integer"; exit 2; }
done

require_running loadgen
log "saturating PHP-FPM: $CONCURRENCY clients x ${DELAY_MS}ms requests for ${DURATION}s"

# Single-quoted on purpose: the variables expand inside the container's shell.
# shellcheck disable=SC2016
compose exec -T -e D="$DURATION" -e C="$CONCURRENCY" -e MS="$DELAY_MS" loadgen sh -c '
  end=$(( $(date +%s) + D ))
  i=0
  while [ "$i" -lt "$C" ]; do
    ( while [ "$(date +%s)" -lt "$end" ]; do
        curl -s -o /dev/null --max-time 30 "http://nginx/slow.php?ms=$MS"
      done ) &
    i=$((i + 1))
  done
  wait
'
log "done; PHP-FPM recovers on its own once the queue drains"
