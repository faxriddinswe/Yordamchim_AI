#!/bin/sh
# Shifrlangan backup'ni ochadi va tekshiradi. JONLI DB'ga TEGMAYDI.
# Foydalanish: restore.sh BACKUP.db.age IDENTITY_FILE OUT.db
#   IDENTITY_FILE = age-keygen bergan maxfiy kalit fayli (serverda saqlanmaydi; restore vaqtida vaqtincha qo'yiladi).
set -eu
umask 077
[ $# -eq 3 ] || { echo "usage: $0 BACKUP.db.age IDENTITY_FILE OUT.db" >&2; exit 2; }
IN="$1"; ID="$2"; OUT="$3"
PY="${PYTHON:-python3}"
[ -f "$IN" ] || { echo "backup fayli yo'q: $IN" >&2; exit 2; }
[ -f "$ID" ] || { echo "kalit fayli yo'q: $ID" >&2; exit 2; }
[ ! -e "$OUT" ] || { echo "OUT mavjud, ustiga yozilmaydi: $OUT" >&2; exit 2; }

age -d -i "$ID" -o "$OUT.part" "$IN" || { rm -f "$OUT.part"; echo "deshifrlash muvaffaqiyatsiz (noto'g'ri kalit?)" >&2; exit 1; }
mv "$OUT.part" "$OUT"

"$PY" - "$OUT" <<'PY'
import sqlite3, sys
c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
r = c.execute("PRAGMA integrity_check").fetchall()
if r != [("ok",)]:
    sys.exit(f"integrity_check: {r}")
try:
    head = c.execute("SELECT version_num FROM alembic_version").fetchall()
except sqlite3.Error as e:
    sys.exit(f"alembic_version o'qilmadi: {e}")
if len(head) != 1:
    sys.exit(f"alembic_version qatorlari: {head}")
print(f"integrity_check: ok\nalembic_version: {head[0][0]}")
for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%\\_fts%' ESCAPE '\\' ORDER BY name").fetchall():
    n = c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
    print(f"  {t}: {n}")
PY
echo "tayyor: $OUT"
