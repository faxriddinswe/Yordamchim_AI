"""Izchil SQLite nusxasi (online backup API). Foydalanish: snapshot.py SRC DST.

WAL rejimidagi jonli DB'dan ham xavfsiz (fayl nusxalashdan farqli). DST
yagona, o'zi yetarli fayl bo'ladi (journal_mode=DELETE) va butunlik tekshiriladi.
"""

from __future__ import annotations

import os
import sqlite3
import sys


def main(src: str, dst: str) -> int:
    if not os.path.isfile(src):
        print(f"snapshot: manba yo'q: {src}", file=sys.stderr)
        return 2
    if os.path.exists(dst):
        print(f"snapshot: maqsad mavjud: {dst}", file=sys.stderr)
        return 2
    s = sqlite3.connect(src, timeout=30)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
        d.execute("PRAGMA journal_mode=DELETE")
        res = d.execute("PRAGMA integrity_check").fetchall()
        if res != [("ok",)]:
            print(f"snapshot: integrity_check muvaffaqiyatsiz: {res}", file=sys.stderr)
            return 3
    finally:
        d.close()
        s.close()
    os.chmod(dst, 0o600)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: snapshot.py SRC DST", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
