#!/usr/bin/env bash
# Point Nginx at a PHP-FPM port nobody listens on, then hot-reload it:
# the config is syntactically valid, so `nginx -t` passes, but every PHP
# request now fails with 502. Expected alert: High5xxRate.
# The config lives inside the container image, never in your checkout.
set -euo pipefail
# shellcheck source=chaos/_lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"

case "${1:-}" in
  -h|--help)
    echo "usage: $0 [--restore]"
    exit 0
    ;;
  --restore)
    log "recreating nginx from its image (known good config)"
    compose up -d --force-recreate --no-deps nginx
    record_change rollback nginx "nginx recreated from image: last known good config restored"
    exit 0
    ;;
  "") ;;
  *)
    echo "unknown argument: $1" >&2
    exit 2
    ;;
esac

require_running nginx
log "changing upstream php-fpm:9000 -> php-fpm:9999 and reloading nginx"
compose exec -T nginx sh -c \
  "sed -i 's/server php-fpm:9000;/server php-fpm:9999;/' /etc/nginx/conf.d/default.conf && nginx -t -q && nginx -s reload"
record_change config_change nginx "upstream php_backend changed from php-fpm:9000 to php-fpm:9999 (nginx -t passed, hot reload)"
log "undo with: $0 --restore"
