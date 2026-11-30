#!/bin/sh
# Kunlik jadval: BACKUP_AT_UTC (HH:MM, standart 22:30 = 03:30 Toshkent). Xato loop'ni to'xtatmaydi.
set -u
AT="${BACKUP_AT_UTC:-22:30}"
HERE="$(cd "$(dirname "$0")" && pwd)"
log() { printf '{"ts":"%s","svc":"backup","msg":"%s"}\n' "$(date -u +%FT%TZ)" "$*"; }

run() { if "$HERE/backup.sh"; then touch /tmp/last_ok; else log "ERROR: backup muvaffaqiyatsiz"; fi; }

[ "${BACKUP_RUN_ON_START:-1}" = "1" ] && run
while :; do
  now="$(date -u +%s)"; target="$(date -u -d "today $AT" +%s)"
  [ "$target" -le "$now" ] && target=$((target + 86400))
  log "keyingi backup: $(date -u -d "@$target" +%FT%TZ)"
  sleep "$((target - now))"
  run
done
