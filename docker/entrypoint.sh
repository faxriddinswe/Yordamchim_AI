#!/bin/sh
# Migratsiyani main'dan OLDIN bajaradi; muvaffaqiyatsiz bo'lsa konteyner ishga tushmaydi.
set -eu
if [ "${SKIP_MIGRATIONS:-0}" != "1" ]; then
    echo '{"level":"INFO","msg":"alembic upgrade head"}'
    alembic upgrade head
fi
exec "$@"
