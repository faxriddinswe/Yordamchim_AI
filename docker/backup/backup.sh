#!/bin/sh
# Bir martalik shifrlangan backup: snapshot -> age (faqat PUBLIC kalit) -> retention.
# Env: BACKUP_AGE_RECIPIENT (majburiy, age1...), DB_PATH, BACKUP_DIR, BACKUP_KEEP_DAILY,
#      BACKUP_KEEP_WEEKLY, BACKUP_WEEKLY_DOW (1=du .. 7=ya), BACKUP_TMPDIR,
#      BACKUP_STATUS_DIR (muvaffaqiyatdan keyin backup_status.json yoziladi; bot uni read-only o'qiydi).
set -eu
umask 022  # shifrlangan natija o'qiladigan (rsync); ochiq snapshot esa 0700 papkada, 0600

DB_PATH="${DB_PATH:-/data/app.db}"
BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP_DAILY="${BACKUP_KEEP_DAILY:-14}"
KEEP_WEEKLY="${BACKUP_KEEP_WEEKLY:-8}"
WEEKLY_DOW="${BACKUP_WEEKLY_DOW:-7}"
TMP_BASE="${BACKUP_TMPDIR:-/tmp}"
STATUS_DIR="${BACKUP_STATUS_DIR:-/backup-status}"
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"

log() { printf '{"ts":"%s","svc":"backup","msg":"%s"}\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*"; exit 1; }

RECIP="${BACKUP_AGE_RECIPIENT:-}"
[ -n "$RECIP" ] || die "BACKUP_AGE_RECIPIENT bo'sh (age1... ommaviy kalit kerak)"
case "$RECIP" in
  AGE-SECRET-KEY-*) die "BACKUP_AGE_RECIPIENT'ga MAXFIY kalit berilgan; faqat ommaviy (age1...) kalit" ;;
  age1*) ;;
  *) die "BACKUP_AGE_RECIPIENT age1... bilan boshlanishi kerak" ;;
esac
case "$KEEP_DAILY$KEEP_WEEKLY" in *[!0-9]*) die "BACKUP_KEEP_* butun son bo'lishi kerak" ;; esac
[ "$KEEP_DAILY" -ge 1 ] && [ "$KEEP_WEEKLY" -ge 1 ] || die "BACKUP_KEEP_* >= 1"

mkdir -p "$BACKUP_DIR/daily" "$BACKUP_DIR/weekly"
[ -d "$STATUS_DIR" ] && [ -w "$STATUS_DIR" ] || die "holat papkasi yozilmaydi: $STATUS_DIR (backup-status volume)"

# Oldindan tekshiruv: ochiq snapshot tmpfs'ga sig'ishi kerak (aks holda jimgina yiqilardi, P2-L3).
DB_BYTES="$(stat -c %s "$DB_PATH" 2>/dev/null || echo 0)"
[ -f "$DB_PATH-wal" ] && DB_BYTES=$((DB_BYTES + $(stat -c %s "$DB_PATH-wal")))
FREE_KB="${BACKUP_FAKE_FREE_KB:-$(df -Pk "$TMP_BASE" | awk 'NR==2 {print $4}')}"  # FAKE: faqat sinov uchun
NEED_KB=$(( (DB_BYTES + DB_BYTES / 5) / 1024 + 1024 ))
[ "$FREE_KB" -ge "$NEED_KB" ] || die "tmpfs yetarli emas: kerak ~${NEED_KB} KB, bor ${FREE_KB} KB (docker-compose.yml backup tmpfs size'ni oshiring)"
WORK="$(mktemp -d "$TMP_BASE/backup.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT INT TERM

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="app-$STAMP.db.age"

"$PY" "$HERE/snapshot.py" "$DB_PATH" "$WORK/snap.db" || die "snapshot muvaffaqiyatsiz"
age -r "$RECIP" -o "$BACKUP_DIR/daily/$NAME.part" "$WORK/snap.db" || { rm -f "$BACKUP_DIR/daily/$NAME.part"; die "age shifrlash muvaffaqiyatsiz"; }
mv "$BACKUP_DIR/daily/$NAME.part" "$BACKUP_DIR/daily/$NAME"
rm -f "$WORK/snap.db"
log "yozildi daily/$NAME ($(wc -c < "$BACKUP_DIR/daily/$NAME") bayt)"

# Holat fayli (mazmunsiz: vaqt + shifrlangan fayl SHA256). Atomik: tmp -> mv.
SHA="$(sha256sum "$BACKUP_DIR/daily/$NAME" | cut -d' ' -f1)"
printf '{"v":1,"at":"%s","sha256_of_age_file":"%s"}\n' "$(date -u +%FT%TZ)" "$SHA" > "$STATUS_DIR/.backup_status.json.part" \
  || die "holat fayli yozilmadi"
chmod 0644 "$STATUS_DIR/.backup_status.json.part"
mv "$STATUS_DIR/.backup_status.json.part" "$STATUS_DIR/backup_status.json"

if [ "$(date -u +%u)" = "$WEEKLY_DOW" ]; then
  cp "$BACKUP_DIR/daily/$NAME" "$BACKUP_DIR/weekly/$NAME"
  log "yozildi weekly/$NAME"
fi

prune() { # dir keep
  # eng yangilari qoladi (nomda UTC vaqt, leksikografik tartib = xronologik)
  ls -1 "$1" | grep -E '^app-[0-9TZ]+\.db\.age$' | sort -r | tail -n +"$(($2 + 1))" | while read -r f; do
    rm -f "$1/$f"; log "o'chirildi $1/$f (retention)"
  done
}
prune "$BACKUP_DIR/daily" "$KEEP_DAILY"
prune "$BACKUP_DIR/weekly" "$KEEP_WEEKLY"
