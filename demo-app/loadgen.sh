#!/bin/sh
# Background traffic so dashboards and alerts have a baseline to compare against.
set -u
TARGET="${TARGET:-http://nginx}"
while true; do
  curl -s -o /dev/null "$TARGET/" || true
  curl -s -o /dev/null "$TARGET/slow.php?ms=150" || true
  curl -s -o /dev/null "$TARGET/upload.php" || true
  sleep 0.5
done
