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

---

# Yangilanish: shifrlangan backup + restore (age), Phase 8 dan oldinga surildi

Sana: 2026-11-30. Production'ga deploy QILINMADI. `app/` ga tegilmadi.

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `docker/backup/Dockerfile` | python:3.12-slim (digest bot bilan bir xil) + rasmiy age v1.3.2 binari (amd64/arm64), `ADD --checksum=sha256:` bilan pinlangan, uid 10001 |
| `docker/backup/snapshot.py` | `sqlite3.Connection.backup` (stdlib) -> `journal_mode=DELETE` -> `integrity_check`, 0600 |
| `docker/backup/backup.sh` | snapshot (tmpfs) -> `age -r $BACKUP_AGE_RECIPIENT` -> `daily/app-<UTC>.db.age` (.part -> mv), yakshanba nusxasi `weekly/`, retention 14 kunlik + 8 haftalik. Maxfiy kalitni recipient sifatida rad etadi |
| `docker/backup/loop.sh` | kunlik jadval (`BACKUP_AT_UTC`, std 22:30 UTC = 03:30 Toshkent), startda ham bir marta, xato loop'ni to'xtatmaydi, healthcheck (`/tmp/last_ok` < 26 soat) |
| `docker/backup/restore.sh` | deshifrlash + integrity_check + alembic_version (aynan 1 qator) + jadval qator soni; jonli DB'ga tegmaydi, mavjud faylni bosmaydi |
| `scripts/test_backup_restore.sh` | to'liq sinov (vaqtincha age juftligi): alembic head DB (WAL) -> backup x2 (retention=1) -> shifr tekshiruvi -> noto'g'ri kalit rad -> maxfiy recipient rad -> restore -> jadval/qator/alembic head mosligi |
| `docker-compose.yml` | `backup` servisi: `bot-data:/data` + `${BACKUP_HOST_DIR:-./backups}:/backups`, read_only, cap_drop ALL, 128m, tmpfs /tmp |
| `.env.example`, `.gitignore` | `BACKUP_*` o'zgaruvchilar; `*.age`, `age-key*.txt` qo'shildi (`backups/`, `*.enc`, `*.key` allaqachon bor) |
| `.github/workflows/ci.yml` | `check` job: apt age + `scripts/test_backup_restore.sh`; `docker` job: backup image build, age versiyasi, uid |
| `docs/RUNBOOK.md` | 7-bo'lim: age-keygen qadamlari, parol menejeri, yoqish, tashqi saqlash variantlari (rsync pull tavsiya, rclone, Telegram), restore, haqiqiy tiklash, yangilash |

## Qanday ishlatish
RUNBOOK 7.1-7.5. Qisqa: `age-keygen` (o'z kompyuteringizda) -> maxfiy kalitni parol menejeriga -> `BACKUP_AGE_RECIPIENT=age1...` `.env` ga -> `mkdir backups && sudo chown 10001:10001 backups` -> `docker compose up -d --build backup`.

## Tekshirildi
- `sh scripts/test_backup_restore.sh`: PASS (15 jadval, alembic head 0003, qatorlar mos, retention, noto'g'ri kalit rad). Lokal age 1.2.1.
- Backup image build (age v1.3.2 checksum bilan), konteynerda `--user 10001 --read-only --cap-drop ALL --tmpfs /tmp noexec` ostida backup.sh ishladi; fayl keyin host'da restore.sh bilan ochildi.
- `docker compose config` `.env` yo'qligi sababli to'liq tekshirilmadi.

## # VERIFY / ochiq xavflar
1. BLOKER (mening hududim emas): `migrations/versions/` da `0002` yo'q, `20261130_0003_notes.py` `down_revision='0002'`; hozir `alembic upgrade head` `KeyError: '0002'` beradi, shu sabab sinov skripti oxirgi marta FAIL ("alembic upgrade"). Ilgari vaqtincha `TMPSTUB_0002.py` turgan paytda PASS bo'lgan. Backend-core 0002 ni qaytarsin, so'ng skriptni qayta yurgizing.
2. age rasmiy checksum fayli chiqarmaydi (faqat sigsum `.proof`): SHA256 yuklab olingan arxivdan hisoblab pinlangan (TOFU), `.proof` tekshirilmadi # VERIFY.
3. `docker run` ostida `docker compose up backup` end-to-end (loop.sh jadvali, healthcheck, bind mount + uid 10001 ruxsati) ishga tushirilmadi; RUNBOOK 7.5 (jonli tiklash buyrug'i) ishga tushirilmadi # VERIFY.
4. `BACKUP_AGE_RECIPIENT` majburiy: `.env`da yo'q bo'lsa butun `docker compose` (bot ham) xato beradi. Ataylab; dev uchun yoqmasa, `profiles: [backup]` ga o'tkazish mumkin (egasi tanlaydi).
5. Backup servisi bot volume'iga rw ulanadi (WAL `-shm` uchun); faqat o'qiydi. Shifrlangan fayllar 0644.
6. Backup muvaffaqiyatsizligida Telegram alert yo'q (faqat healthcheck/log). Tashqi (off-host) nusxa egasi tanlamaguncha YO'Q. Haftalik Telegram document app tomonida, qilinmagan.
7. Hali qilinmagan: deploy/rollback skriptlari, VPS hardening, pre-commit gitleaks.

---

# Faza 2 (security-reviewer: P2-M2, P2-L3/L4/L5, Info) — 2026-11-30
Production'ga deploy QILINMADI.

## P2-M2: /wipe oldidan backup yangiligi (fail-closed)
- `docker/backup/backup.sh`: muvaffaqiyatli shifrlashdan keyin `$BACKUP_STATUS_DIR/backup_status.json` (atomik) = `{"v":1,"at":ISO-UTC,"sha256_of_age_file":hex}` (mazmunsiz). Holat papkasi yozilmasa backup xato bilan tugaydi.
- Compose: yangi named volume `backup-status`: backup rw (`/backup-status`), bot `:ro`. Bot backup papkasini ko'rmaydi. Ikkala Dockerfile'da `/backup-status` uid 10001 egaligida (volume egaligi shundan ko'chadi).
- `app/core/backup_status.py`: `BackupStatus(path, max_age).check(clock) -> Freshness.FRESH|STALE|MISSING` (yo'q/buzuq/tz'siz/kelajakdagi vaqt = MISSING), `wipe_hook(clock)` (yangi bo'lmasa `BackupNotFresh`), `alert_if_unhealthy`.
- `app/main.py`: `WipeFlow(..., backup=backup_status.wipe_hook(clock))` (WipeFlow o'zgarmadi: hook xatosi -> `wipe.backup_failed`, hech narsa o'chmaydi).
- Sozlamalar (`app/core/config.py`, `.env.example`): `BACKUP_REQUIRED_FOR_WIPE` (default true; dev'da false -> hook ham alert ham yo'q), `BACKUP_MAX_AGE_HOURS` (26), `BACKUP_STATUS_PATH`.
- i18n: `wipe.warn` ga "oxirgi 24 soatgacha ma'lumot backupda yo'q bo'lishi" va "backuplarda 8 haftagacha qoladi" qo'shildi; `wipe.backup_failed` matni yangilandi.

## P2-L3 / L4 / L5 / Info
- L3: `app/wiring.py` `start_scheduler(..., backup_status=)` kunlik maintenance'ga `backup_status` vazifasini ulaydi: stale/missing bo'lsa `Alerter.notify_owner("backup.stale", ...)`. `backup.sh` tmpfs oldindan tekshiruvi (DB+WAL hajmi vs `df`): sig'masa `tmpfs yetarli emas` xatosi.
- L4: backup servisi `network_mode: none`.
- L5: RUNBOOK 7.2 (holat fayli, alert, tmpfs), 7.4/7.5 (yagona `umask 077` papka, `shred -u restored.db`, `before-restore` 7 kun ichida o'chirish, restore'ni owner kompyuterida qilish tavsiyasi), 7.6.
- Info: `.dockerignore` ga age kalit naqshlari; CI backup sinovida age v1.3.2 SHA256 bilan pinlandi (Dockerfile bilan bir xil; yangilash RUNBOOK 7.6).

## Testlar
`tests/test_backup_status.py` (fresh/stale/missing/corrupt/future, hook, alert, wipe rad etilishi va ruxsat); `scripts/test_backup_restore.sh` kengaytirildi (holat fayli sha/vaqt, holat papkasi yo'q, tmpfs yetarli emas) — PASS. ruff/mypy/pytest yashil.

## # VERIFY / ochiq xavflar
1. `docker compose up` bilan `backup-status` volume egaligi (uid 10001) va `network_mode: none` + `docker compose exec backup` real Docker'da sinalmadi (faqat `compose config`); birinchi deploy'da tekshiring (`docker compose exec bot ls -l /backup-status`).
2. `BACKUP_FAKE_FREE_KB` backup.sh'da faqat sinov uchun; prod env'ga qo'ymang.
3. Alert kunlik (03:30 Toshkent maintenance) — backup yiqilgandan keyin 24-48 soatgacha kechikishi mumkin; wipe esa darhol rad etiladi.
4. Wipe kodi 5 daqiqalik tasdiqdan KEYIN tekshiriladi (backup eski bo'lsa foydalanuvchi qayta urinadi); `/wipe` boshida oldindan tekshiruv qo'shilmadi (WipeFlow.start o'zgartirilmadi).
5. Backup'dagi wipe qilingan ma'lumot 8 hafta qoladi (qabul qilingan, ogohlantirishda aytiladi).
6. `shred` SSD/COW fayl tizimlarida kafolat bermaydi (RUNBOOK'da eslatilgan).
