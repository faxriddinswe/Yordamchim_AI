# RUNBOOK (dastlabki versiya, Faza 1)

Holat: lokal/dev ishga tushirish va yangilash yozilgan. Backup/restore yozilgan (7-bo'lim); deploy/rollback skriptlari va VPS hardening HALI YOZILMAGAN. Production'ga deploy faqat egasining ruxsati bilan.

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

## 7. Backup / restore (age)
Sxema: `backup` servisi (compose, alohida kichik image `docker/backup/Dockerfile`) har kuni 22:30 UTC (03:30 Toshkent) va ishga tushganda: `sqlite3` online backup API (`Connection.backup`, WAL'da ham izchil) -> `PRAGMA integrity_check` -> `age -r <PUBLIC kalit>` -> `/backups/daily/app-<UTC vaqt>.db.age`. Yakshanba nusxasi `weekly/` ga ham qo'yiladi. Retention: 14 kunlik + 8 haftalik (`BACKUP_KEEP_DAILY/WEEKLY`). Serverda faqat PUBLIC kalit bor; maxfiy kalit serverda bo'lmaydi (skript `AGE-SECRET-KEY-` ni recipient sifatida rad etadi). Ochiq (shifrlanmagan) snapshot faqat konteyner tmpfs'ida (0600) yashaydi va tugagach o'chiriladi. `BACKUP_AGE_RECIPIENT` yo'q bo'lsa `docker compose` xato beradi (backup'siz ishga tushmaydi, ataylab).

### 7.1 Kalit juftligini yaratish (egasi, BIR MARTA, serverda EMAS, o'z kompyuteringizda)
```
sudo apt install age            # yoki: https://github.com/FiloSottile/age/releases (go install / binar)
age-keygen -o age-backup-key.txt
```
Chiqish: `Public key: age1...` (ekranda) va fayl ichida `# public key: age1...` + `AGE-SECRET-KEY-1...` qatori.
1. `AGE-SECRET-KEY-...` qatorini (butun faylni) parol menejeriga saqlang (secure note) + yana bitta oflayn nusxa (masalan, chop etilgan qog'oz yoki USB). Yo'qolsa, barcha backup'lar o'qilmaydi; bu tiklab bo'lmaydi.
2. Keyin kompyuterdagi `age-backup-key.txt` ni o'chiring (`shred -u age-backup-key.txt`). Repoga tushmasligi uchun `.gitignore`da `age-key*.txt`, `*.age`, `backups/` bor.
3. Faqat `age1...` ommaviy kalitni serverdagi `.env` ga yozing: `BACKUP_AGE_RECIPIENT=age1...`. Maxfiy kalitni `.env` ga, chatga, repoga yozmang.
4. Kalit almashtirish: yangi juftlik -> `.env` yangilash -> `docker compose up -d backup`. Eski backup'lar eski maxfiy kalit bilan ochiladi: eski kalitni ham saqlang.

### 7.2 Yoqish
```
mkdir -p backups && sudo chown 10001:10001 backups   # konteyner uid 10001
docker compose up -d --build backup
docker compose logs backup                            # "yozildi daily/app-....db.age"
```
`BACKUP_HOST_DIR` bilan boshqa papka berish mumkin (u ham uid 10001 yozadigan bo'lsin). Backup fayllari shifrlangani uchun 0644 (rsync qilish oson). Servis salomatligi: `docker compose ps` (healthcheck: oxirgi muvaffaqiyatli backup < 26 soat).
Holat fayli: har muvaffaqiyatli backupdan keyin `backup` servisi `backup-status` volume'ga `backup_status.json` ({"v","at" UTC,"sha256_of_age_file"}; mazmunsiz) yozadi. Bot bu volume'ni `/backup-status` ga READ-ONLY ulaydi (backup papkasini ko'rmaydi). Bot undan ikki joyda foydalanadi: (1) `/wipe` tasdiqlanganda fayl yo'q/buzuq yoki `BACKUP_MAX_AGE_HOURS` (26) dan eski bo'lsa wipe RAD ETILADI (fail-closed); (2) kunlik maintenance (03:30 Toshkent) backup yangi emasligini ko'rsa owner'ga `backup.stale` alert yuboradi. Dev'da backup yo'q bo'lsa `BACKUP_REQUIRED_FOR_WIPE=false` (`.env.example`). Qaror: wipe qilingan ma'lumot shifrlangan backuplarda 8 haftagacha qoladi (wipe ogohlantirishida aytiladi).
Tmpfs: ochiq snapshot backup konteyner tmpfs'iga (128m) yoziladi. DB (+WAL) sig'masa backup aniq xato bilan to'xtaydi (`tmpfs yetarli emas`) -> holat eskiradi -> alert. DB ~80 MB dan oshsa compose'da backup `tmpfs` size'ni oshiring (mem_limit ham).
Backup konteyneri `network_mode: none` (tarmoqsiz); `docker compose exec backup ...` ishlaydi.
Qo'lda hozir backup: `docker compose exec backup /opt/backup/backup.sh`.

### 7.3 Tashqi saqlash (tanlovni egasi qiladi; lokal papka server diski bilan birga yo'qolishi mumkin)
Fayllar shifrlangan, shuning uchun uchinchi tomon saqlashi xavfsiz (faqat maxfiy kalit sizda). Variantlar:
| Variant | Qanday | Izoh |
|---|---|---|
| Boshqa mashinaga rsync (uy kompyuteri/NAS) | o'sha mashinadan cron: `rsync -a --ignore-existing user@vps:/path/backups/ ~/yordamchim-backups/` (SSH kalit, parolsiz) | Pull modeli: VPS'da tashqi kirish kaliti saqlanmaydi. Tavsiya etiladi |
| rclone -> bulut (B2/S3/Drive) | `rclone copy backups remote:yordamchim --immutable` cron/systemd timer | Kalit/token VPS'da turadi; faqat yozish ruxsatli kalit oling |
| Telegram document (haftalik) | ARCHITECTURE bo'yicha reja; app kodi hududi, hali qilinmagan | Shifrlangan fayl Telegram serverlariga ketadi; hajm limiti bor |
Tanlanmaguncha tashqi nusxa YO'Q.

### 7.4 Restore (jonli DB'ga tegmasdan tekshirish)
Imkoni bo'lsa restore'ni SERVERDA emas, owner kompyuterida qiling (backup faylini `rsync` bilan oling): maxfiy kalit serverga tushmaydi. Yagona ishchi papka (faqat egasi o'qiydi):
```
umask 077; mkdir -p ~/restore-work && cd ~/restore-work
# maxfiy kalitni parol menejeridan id.txt ga qo'ying (0600)
sh /repo/docker/backup/restore.sh /path/backups/daily/app-<vaqt>.db.age id.txt restored.db
```
Chiqish: `integrity_check: ok`, `alembic_version` va jadvallar qator soni. Tekshirib bo'lgach DARHOL: `shred -u id.txt` (agar 7.5 ga o'tmasangiz, `shred -u restored.db` ham). `restored.db` ochiq (shifrlanmagan) DB: kerak bo'lmaganda qoldirmang.

### 7.5 Haqiqiy tiklash (jonli DB almashtirish, faqat egasi qaroriga ko'ra)
7.4 dagi papkada (`~/restore-work/restored.db`; serverda bo'lsa o'sha `umask 077` papka):
```
docker compose stop bot backup
docker compose run --rm --no-deps -v "$PWD/restored.db:/restore.db:ro" --entrypoint sh bot -c \
  'cp /data/app.db /data/app.db.before-restore && rm -f /data/app.db-wal /data/app.db-shm && cp /restore.db /data/app.db'
docker compose up -d bot backup      # entrypoint alembic upgrade head bajaradi (eski backup -> sxema yangilanadi)
shred -u restored.db                 # ochiq nusxa darhol o'chiriladi
```
Restore'dan keyin `docker compose logs bot` va botga `/start`. `app.db.before-restore` ham ochiq (shifrlanmagan) DB: ishlayotganiga ishonch hosil qilgach, EN KO'PI BILAN 7 kun ichida o'chiring:
`docker compose run --rm --no-deps --entrypoint sh bot -c 'rm -f /data/app.db.before-restore'` (kerak bo'lsa avval `shred -u`). Eslatma: `shred` zamonaviy FS/SSD'da kafolat bermaydi; shuning uchun asosiy himoya: diskni shifrlash (VPS hardening) va nusxalarni kam saqlash.

### 7.6 Sinov va yangilash
- Avtomatik sinov: `sh scripts/test_backup_restore.sh` (vaqtincha kalit juftligi: alembic head DB -> backup -> shifr tekshiruvi -> noto'g'ri kalit rad -> maxfiy kalit recipient rad -> restore -> jadval/qator/alembic head mosligi -> retention). CI `check` job'ida ishlaydi. Production kaliti bilan haqiqiy restore mashqini egasi birinchi backup'dan keyin va keyin har chorakda qiladi (7.4).
- age yangilash (`.github/workflows/ci.yml` backup sinovidagi age URL/SHA256 bilan BIR XIL versiya bo'lsin, ikkalasini birga yangilang): `docker/backup/Dockerfile` da versiya URL'i va `--checksum=sha256:` (amd64/arm64). age rasmiy checksum fayli chiqarmaydi (faqat sigsum `.proof`), shuning uchun SHA256 yuklab olingan arxivdan hisoblanadi: `curl -sLO <url>; sha256sum <fayl>`. Qo'lda yoki reliz sahifasidan taqqoslang.

## 8. Maxfiylik tekshiruvi (CI)
CI `secrets` job'i gitleaks'ni to'liq tarixda ishga tushiradi (`.gitleaks.toml`). Lokal: `gitleaks detect --redact`. Yolg'on-ijobiy bo'lsa allowlist'ga faqat aniq yo'l/qiymat qo'shing.
