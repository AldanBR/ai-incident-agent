#!/usr/bin/env bash
# Fill the app's data volume to ~93%.
# Safe by construction: the volume is a 200 MiB tmpfs (see docker-compose.yml),
# so this can never fill your real disk. Expected alert: DiskAlmostFull.
set -euo pipefail
# shellcheck source=chaos/_lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"

FILE=/var/www/data/chaos-fill.bin
SIZE_MB="${SIZE_MB:-186}"

case "${1:-}" in
  -h|--help)
    echo "usage: $0 [--clean]   (env: SIZE_MB=$SIZE_MB)"
    exit 0
    ;;
  --clean)
    require_running php-fpm
    compose exec -T php-fpm rm -f "$FILE"
    log "removed $FILE"
    exit 0
    ;;
  "") ;;
  *)
    echo "unknown argument: $1" >&2
    exit 2
    ;;
esac

if ! [[ "$SIZE_MB" =~ ^[0-9]+$ ]] || (( SIZE_MB >= 200 )); then
  log "SIZE_MB must be an integer below 200"
  exit 2
fi

require_running php-fpm
log "writing ${SIZE_MB} MiB to $FILE on the demo-data tmpfs volume"
compose exec -T php-fpm sh -c "dd if=/dev/zero of=$FILE bs=1M count=$SIZE_MB 2>/dev/null"
compose exec -T php-fpm df -h /var/www/data >&2
log "undo with: $0 --clean"
