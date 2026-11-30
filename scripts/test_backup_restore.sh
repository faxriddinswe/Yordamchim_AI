#!/bin/sh
# To'liq backup sinovi (vaqtinchalik age kalit juftligi, haqiqiy sirlarsiz):
#   alembic head DB -> qator qo'shish -> backup.sh -> shifrlanganini tekshirish -> restore.sh
#   -> alembic head va jadval qatorlari mosligi -> noto'g'ri kalit rad etilishi -> retention.
# Talab: age, age-keygen, python3 + alembic muhiti (uv run yoki .venv). Repo ildizidan: sh scripts/test_backup_restore.sh
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
W="$(mktemp -d "${TMPDIR:-/tmp}/bkptest.XXXXXX")"
trap 'rm -rf "$W"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

if command -v uv >/dev/null 2>&1; then RUN="uv run --frozen"; else RUN=""; fi
PY=python3  # backup/restore faqat stdlib

mkdir -p "$W/data" "$W/backups" "$W/status"
age-keygen -o "$W/id.txt" 2>"$W/pub.txt"; REC="$(sed -n 's/^Public key: //p' "$W/pub.txt")"
age-keygen -o "$W/other.txt" 2>/dev/null
[ -n "$REC" ] || fail "public kalit olinmadi"

# 1. Haqiqiy sxema (alembic head) + sinov qatorlari, WAL rejimida
cd "$ROOT"
DATABASE_URL="sqlite+aiosqlite:///$W/data/app.db" $RUN alembic upgrade head >/dev/null 2>&1 || fail "alembic upgrade"
$PY - "$W/data/app.db" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("PRAGMA journal_mode=WAL")
cols = [(r[1], r[2], r[3], r[4]) for r in c.execute("PRAGMA table_info(cache_entries)")]
# NOT NULL ustunlarni turiga qarab to'ldiramiz
vals = {"TEXT": "x", "VARCHAR": "x", "INTEGER": 1, "DATETIME": "2026-01-01 00:00:00", "BLOB": b"x", "JSON": "{}", "BOOLEAN": 0}
for i in range(3):
    names, ph, args = [], [], []
    for n, t, nn, d in cols:
        if nn and d is None:
            base = t.split("(")[0].upper()
            v = vals.get(base, "x")
            if base in ("TEXT", "VARCHAR"): v = f"{n}-{i}"
            names.append(f'"{n}"'); ph.append("?"); args.append(v)
    c.execute(f'INSERT INTO cache_entries ({",".join(names)}) VALUES ({",".join(ph)})', args)
c.commit()
print("cache_entries:", c.execute("select count(*) from cache_entries").fetchone()[0])
PY

# 2. Backup (jonli WAL DB'dan; ikki marta: retention uchun KEEP_DAILY=1)
export DB_PATH="$W/data/app.db" BACKUP_DIR="$W/backups" BACKUP_AGE_RECIPIENT="$REC" BACKUP_TMPDIR="$W" PYTHON=python3
export BACKUP_KEEP_DAILY=1 BACKUP_KEEP_WEEKLY=1 BACKUP_STATUS_DIR="$W/status"
sh docker/backup/backup.sh >/dev/null || fail "backup.sh"
sleep 1
sh docker/backup/backup.sh >/dev/null || fail "backup.sh (2)"
N="$(ls "$W/backups/daily" | wc -l)"; [ "$N" -eq 1 ] || fail "retention: daily=$N (kutilgan 1)"
F="$W/backups/daily/$(ls "$W/backups/daily")"
case "$(head -c 21 "$F")" in "age-encryption.org/v1"*) ;; *) fail "fayl age formatida emas" ;; esac
if grep -q "SQLite format" "$F"; then fail "backup shifrlanmagan"; fi
[ -z "$(find "$W" -maxdepth 1 -name 'backup.*')" ] || fail "vaqtinchalik snapshot qolib ketdi"

# 2b. Holat fayli: JSON, UTC vaqt, shifrlangan faylning SHA256 si; ochiq mazmun yo'q
S="$W/status/backup_status.json"
[ -f "$S" ] || fail "holat fayli yozilmadi"
$PY - "$S" "$F" <<'PY' || fail "holat fayli noto'g'ri"
import hashlib, json, sys
from datetime import datetime, timedelta, timezone
d = json.load(open(sys.argv[1]))
assert set(d) == {"v", "at", "sha256_of_age_file"}, d
at = datetime.fromisoformat(d["at"].replace("Z", "+00:00"))
assert abs(datetime.now(timezone.utc) - at) < timedelta(minutes=5), at
assert d["sha256_of_age_file"] == hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest()
PY
# Yozilmaydigan holat papkasi -> aniq xato; tmpfs yetarli emas -> aniq xato (P2-L3)
if BACKUP_STATUS_DIR="$W/nostatus" sh docker/backup/backup.sh >/dev/null 2>&1; then fail "holat papkasi yo'q, lekin backup o'tdi"; fi
BEFORE="$(ls "$W/backups/daily")"
dd if=/dev/zero of="$W/big.db" bs=1M count=3 2>/dev/null
if DB_PATH="$W/big.db" BACKUP_TMPDIR="$W" BACKUP_FAKE_FREE_KB=1 sh docker/backup/backup.sh >"$W/big.out" 2>&1; then fail "tmpfs tekshiruvi ishlamadi"; fi
grep -q "tmpfs yetarli emas" "$W/big.out" || fail "tmpfs xatosi aniq emas: $(cat "$W/big.out")"
[ "$BEFORE" = "$(ls "$W/backups/daily")" ] || fail "xatoda yangi fayl paydo bo'ldi"

# 3. Noto'g'ri kalit va maxfiy kalitni recipient sifatida berish rad etilishi
if sh docker/backup/restore.sh "$F" "$W/other.txt" "$W/bad.db" >/dev/null 2>&1; then fail "noto'g'ri kalit bilan ochildi"; fi
[ ! -e "$W/bad.db" ] || fail "bad.db qolgan"
if BACKUP_AGE_RECIPIENT="$(grep AGE-SECRET-KEY "$W/id.txt")" sh docker/backup/backup.sh >/dev/null 2>&1; then fail "maxfiy kalit recipient sifatida qabul qilindi"; fi

# 4. Restore + solishtirish
sh docker/backup/restore.sh "$F" "$W/id.txt" "$W/restored.db" >"$W/restore.out" || fail "restore.sh"
$PY - "$W/data/app.db" "$W/restored.db" <<'PY'
import sqlite3, sys
a, b = (sqlite3.connect(p) for p in sys.argv[1:3])
ta = [r[0] for r in a.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by 1")]
tb = [r[0] for r in b.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by 1")]
assert ta == tb, (ta, tb)
for t in ta:
    ca, cb = (x.execute(f'select count(*) from "{t}"').fetchone()[0] for x in (a, b))
    assert ca == cb, (t, ca, cb)
ha = a.execute("select version_num from alembic_version").fetchone()
hb = b.execute("select version_num from alembic_version").fetchone()
assert ha == hb and ha, (ha, hb)
assert b.execute("select count(*) from cache_entries").fetchone()[0] == 3
print(f"OK: {len(ta)} jadval, alembic head {hb[0]}")
PY
echo "PASS: backup -> age -> restore"
