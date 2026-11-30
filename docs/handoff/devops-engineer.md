# Handoff: devops-engineer (Faza 1: Docker + CI skeleti)

Sana: 2026-11-30. Production'ga deploy QILINMADI. Backup/restore, deploy/rollback skriptlari, RUNBOOK, VPS hardening hali yozilmagan.

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `docker/Dockerfile` | Multi-stage: `ghcr.io/astral-sh/uv:0.13.10` -> builder (`uv sync --frozen --no-dev --no-install-project`, venv `/opt/venv`) -> `python:3.12-slim` runtime, non-root uid 10001, `/data` volume, HEALTHCHECK (stdlib urllib -> 127.0.0.1:$HEALTH_PORT/health), tests/docs image'ga kirmaydi |
| `docker/entrypoint.sh` | `alembic upgrade head` -> `exec python -m app.main`. Migratsiya xatosida konteyner ishga tushmaydi. `SKIP_MIGRATIONS=1` bilan o'chiriladi |
| `docker-compose.yml` | `bot` servisi, `.env`, named volume `bot-data:/data`, `DATABASE_URL` compose'da `sqlite+aiosqlite:////data/app.db` ga majburlanadi, `restart: unless-stopped`, mem_limit/memswap 700m, cpus 1, read_only + tmpfs /tmp, cap_drop ALL, no-new-privileges, json-file log rotatsiya (10m x3), port e'lon qilinmaydi |
| `.dockerignore` | .env*, .git, data, tests, docs, kesh |
| `.github/workflows/ci.yml` | `check` (uv sync --frozen, ruff check, ruff format --check, mypy, pytest), `audit` (uv export -> pip-audit 2.10.1), `docker` (build, FTS5 tekshiruvi, non-root, tokensiz config xatosi). Barcha action'lar commit SHA'ga pinlangan (2026-11-30 latest release): checkout v7.0.1, setup-uv v10.4.0, setup-buildx v4.4.1, build-push v7.4.0. `permissions: contents: read` |

## Qanday ishlatish
```
cp .env.example .env   # to'ldirish (DATABASE_URL compose'da baribir bosib o'tiladi)
docker compose up -d --build
docker compose logs -f bot
```

## Tekshirildi (lokal docker 29.10.1)
- Build muvaffaqiyatli; image ~416 MB (venv 199 MB, base 88 MB).
- Image SQLite 3.46.1: FTS5 `unicode61 remove_diacritics 2` ishlaydi ("Café" <- 'cafe' topiladi). Backend-core VERIFY #1 yopildi (CI'da ham tekshiriladi).
- Tokensiz: konfiguratsiya xatosi (qiymatsiz), exit 1. Soxta (format to'g'ri) token + `--read-only --cap-drop ALL`: migratsiya o'tdi, polling boshlandi, `telegram_unauthorized` bilan exit 1 (kutilgan).
- uid 10001 tasdiqlandi.
- `docker compose config` `.env` yo'qligi sababli tekshirilmadi (fayl yo'q); `up` ishga tushirilmadi.

## # VERIFY / ochiq
1. CI workflow GitHub'da hali ishlamagan (repo remote yo'q, `.git` bor lekin push qilinmagan): birinchi run'da `uvx pip-audit==2.10.1 --disable-pip --no-deps -r` bayroqlari va `docker/build-push-action` `load: true` + gha cache tekshirilsin. `uv audit` ishlatilmadi (barqarorligi tekshirilmagan).
2. Base image'lar digest bilan pinlanmagan (`python:3.12-slim`, uv tag'i pinlangan). Reproducibility uchun keyin `@sha256` qo'shish; Dependabot/Renovate yo'q.
3. HEALTHCHECK scheduler yoshi/polling holatini main.py /health qo'shganiga qarab ko'radi (hozir faqat DB ping). Scheduler qo'shilganda tekshirilsin.
4. `read_only: true` + `/data` yagona yozuvchi joy; yangi modul (matplotlib kesh, heartbeat fayli) boshqa joyga yozsa `/tmp` yoki `/data` ishlatsin, aks holda crash. `MPLCONFIGDIR=/tmp` kerak bo'lishi mumkin (matplotlib qo'shilganda).
5. 1 GB RAM: mem_limit 700m (ADR-0003); swap faylini serverda hardening bosqichida yaratish (hali yozilmagan).
6. Postgres'ga o'tilsa compose'dagi `DATABASE_URL` override olib tashlanadi.
7. Keyingi qadamlar (devops): age-shifrlangan backup + restore sinovi, deploy/rollback skriptlari, RUNBOOK.md, VPS hardening ro'yxati.
