# RUNBOOK (dastlabki versiya, Faza 1)

Holat: lokal/dev ishga tushirish va yangilash yozilgan. Backup/restore, deploy/rollback skriptlari va VPS hardening HALI YOZILMAGAN. Production'ga deploy faqat egasining ruxsati bilan.

## 1. Lokal ishga tushirish (Docker)
Talab: Docker + compose plugin.
```
cp .env.example .env        # to'ldiring (2-bo'lim)
chmod 600 .env
docker compose up -d --build
docker compose ps           # STATUS: healthy (start-period 40s)
```
Compose konteyner ichida `DATABASE_URL`ni `sqlite+aiosqlite:////data/app.db` (named volume `bot-data`) ga va `APP_ENV=prod` ga majburlaydi. Port e'lon qilinmaydi (long polling).

Docker'siz (dev): `uv sync --frozen`, `uv run alembic upgrade head`, `uv run python -m app.main`. Testlar: `uv run ruff check . && uv run mypy && uv run pytest -q`.

## 2. `.env` tayyorlash
Majburiy: `TELEGRAM_BOT_TOKEN` (@BotFather), `OWNER_TELEGRAM_ID` (raqamli ID), `APP_ENCRYPTION_KEY`, `DATABASE_URL` (compose'da bosib o'tiladi, baribir to'ldiring yoki dev qiymat bering).
Kalit yaratish:
```
python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```
- `.env` ni hech qachon commit qilmang (`.gitignore`da). Kalitni parol menejerida saqlang: yo'qolsa shifrlangan ma'lumot tiklanmaydi.
- LLM ixtiyoriy: `LLM_PROVIDER` + tanlangan provayder kaliti. Gemini tanlansa, billing (paid tier) yoqilganini qo'lda tasdiqlang (free tier ma'lumotni o'qitadi).
- `LOG_LEVEL=DEBUG` ni prod'da ishlatmang (prompt matni log'ga tushishi mumkin).
- BotFather: `/setjoingroups` -> Disable (bot guruhga qo'shilmasin).
- Tokenlar rotatsiyasi: bot token `/revoke` (BotFather) -> `.env` -> `docker compose up -d`.

## 3. Compose buyruqlari
| Maqsad | Buyruq |
|---|---|
| Ishga tushirish / qayta build | `docker compose up -d --build` |
| To'xtatish (ma'lumot qoladi) | `docker compose down` |
| Qayta ishga tushirish | `docker compose restart bot` |
| Holat | `docker compose ps` |
| Konteynerga kirish (non-root) | `docker compose exec bot sh` |
| Migratsiya qo'lda | `docker compose exec bot alembic upgrade head` (entrypoint har startda o'zi bajaradi) |
HALOKATLI: `docker compose down -v` named volume'ni (butun DB) o'chiradi. Faqat backup bor va ega ruxsat bergan bo'lsa.

## 4. Loglarni ko'rish
```
docker compose logs -f bot            # JSON qatorlar, oqim
docker compose logs --since 1h bot | tail -200
docker compose logs bot | grep '"level": "ERROR"'
```
Log rotatsiya: json-file 10 MB x 3. Sirlar redaction filtridan o'tadi, lekin log'ni uchinchi tomonga yuborishdan oldin qo'lda ko'zdan kechiring.

## 5. Yangilash (kod)
```
git pull --ff-only
docker compose up -d --build     # migratsiya entrypoint'da; muvaffaqiyatsiz bo'lsa konteyner ko'tarilmaydi
docker compose logs --since 5m bot
```
Oldin CI yashil bo'lsin. Migratsiya xatosida: `docker compose logs bot`, oldingi commit'ga `git checkout <sha>` + qayta build (DB orqaga qaytarish uchun backup kerak, 7-bo'lim).

## 6. Base image'larni yangilash (digest pin)
`docker/Dockerfile` da `python:3.12-slim@sha256:...` va `ghcr.io/astral-sh/uv:<ver>@sha256:...` pinlangan. Dependabot (`docker`, haftalik) PR ochadi. Qo'lda:
```
docker buildx imagetools inspect python:3.12-slim | grep -m1 Digest
docker buildx imagetools inspect ghcr.io/astral-sh/uv:<ver> | grep -m1 Digest
```
1. Digest'ni (index digest, multi-arch) `FROM` qatorlarida almashtiring, sanani izohda yangilang.
2. `docker build -f docker/Dockerfile -t yordamchim:local .`, FTS5 va non-root tekshiruvi (CI shuni bajaradi), konteyner startini sinang.
3. uv versiyasi o'zgarsa `.github/workflows/ci.yml` dagi `UV_VERSION` ni ham moslang.
Boshqa pinlar: GitHub Action'lar (SHA + izohdagi versiya; Dependabot yangilaydi), gitleaks (`GITLEAKS_VERSION` + `GITLEAKS_SHA256` ci.yml da; yangi versiyada rasmiy `gitleaks_<ver>_checksums.txt` dan linux_x64 SHA256 oling).

## 7. Backup / restore — Phase 8, age kaliti kerak
HALI AMALGA OSHIRILMAGAN. Reja: `age` bilan shifrlangan DB nusxasi (SQLite `.backup`), egasining age ommaviy kaliti repo/serverda, maxfiy kalit serverdan tashqarida; restore'ni tozalangan muhitda muntazam sinash. Hozircha `bot-data` volume yagona nusxa: muhim ma'lumot paydo bo'lishidan oldin backup yozilishi shart.

## 8. Maxfiylik tekshiruvi (CI)
CI `secrets` job'i gitleaks'ni to'liq tarixda ishga tushiradi (`.gitleaks.toml`). Lokal: `gitleaks detect --redact`. Yolg'on-ijobiy bo'lsa allowlist'ga faqat aniq yo'l/qiymat qo'shing.
