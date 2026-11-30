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

---

# Yangilanish: security-reviewer topilmalari (M-6, L-8, L-9) + RUNBOOK

Sana: 2026-11-30. Production'ga deploy QILINMADI. `app/` ga tegilmadi.

| Topilma | Qilingan ish |
|---|---|
| M-6 gitleaks | `ci.yml` ga `secrets` job: `fetch-depth: 0`, rasmiy binar gitleaks v8.30.1 (tag `83d9cd68`), SHA256 `551f6fc8...470eb` rasmiy `checksums.txt` dan olingan va `sha256sum -c` bilan tekshiriladi, `detect --redact --exit-code 1`. `gitleaks-action` v3.0.0 ishlatilmadi: binar+checksum sirt maydonini kamaytiradi (va action litsenziya talab qilishi mumkin # VERIFY). `.gitleaks.toml`: `useDefault`, allowlist bo'sh (4 commit tarixi + ishchi daraxtda yolg'on-ijobiy topilmadi; test soxta tokenlari standart qoidalarga tushmadi). Lokal tekshirildi: tarix, `--no-git`, va ataylab qo'yilgan soxta ghp_ token topildi. Pre-commit hali YO'Q. |
| L-8 digest | `python:3.12-slim@sha256:5b5fe805...15016`, `uv:0.13.10@sha256:a3ea1357...1774f` (registrdan `imagetools inspect`, index digest), `FROM` qatorlarida to'g'ridan-to'g'ri (Dependabot ARG'ni o'qimaydi). `.github/dependabot.yml`: uv, github-actions, docker (`/docker`), haftalik dushanba 07:00 Tashkent. Yangilash tartibi RUNBOOK 6-bo'lim. CI `UV_VERSION=0.13.10` Dockerfile bilan bir xil. |
| L-9 | compose: `/tmp:size=64m,noexec,nosuid,nodev`. Image qayta build qilindi; konteyner `--read-only --cap-drop ALL --tmpfs ...noexec` bilan migratsiyadan o'tib polling'ga yetdi (`telegram_unauthorized` soxta token uchun kutilgan). |
| RUNBOOK | `docs/RUNBOOK.md`: lokal ishga tushirish, `.env`, compose buyruqlari, loglar, yangilash, base image yangilash, gitleaks. Backup/restore: "Phase 8, age kaliti kerak" belgilangan. |

## # VERIFY / ochiq
1. `dependabot.yml` dagi `package-ecosystem: "uv"` va CI'dagi yangi `secrets` job GitHub'da hali ishlamagan (remote yo'q); birinchi push'da tekshirilsin.
2. `gitleaks-action` o'rniga binar ishlatilgani; action litsenziya talabi (tashkilot hisoblari) # VERIFY, hozir kerak emas.
3. `docker compose config/up` `.env` yo'qligi sababli lokal ishga tushirilmadi; compose YAML parse tekshirildi, tmpfs bilan `docker run` sinovi o'tdi.
4. Oldingi ochiq bandlar (HEALTHCHECK chuqurligi, matplotlib `MPLCONFIGDIR`, swap, Postgres override) o'zgarishsiz. Qolgan devops ishlari: age backup/restore (Phase 8), deploy/rollback skriptlari, VPS hardening, pre-commit gitleaks.
