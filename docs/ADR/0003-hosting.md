# ADR-0003: Hosting — kichik VPS (Hetzner Cloud CPX02, Helsinki)

- Holat: **Qabul qilindi** (2026-11-30). Production deploy baribir owner ruxsati bilan (BRIEF).

## Kontekst
Bot 24/7 ishlashi kerak: eslatmalar aniq vaqtda, monitoring har 5 daqiqa, 08:00 hisobot. Long polling (inbound port kerak emas). Resurs: Python process ~150-300 MB RAM (aiogram + SQLAlchemy + matplotlib lazy import), SQLite fayl <100 MB. Byudjet ~$5-10/oy (hammasi bilan).

## Variantlar

| Variant | Oylik narx | Uptime | Xavf |
|---|---|---|---|
| Owner'ning o'z kompyuteri | ~$0 (elektr) | Kompyuter uxlasa/o'chsa eslatma va monitoring to'xtaydi; uy interneti/elektr uzilishi | Disk shifrlanmagan bo'lsa ma'lumot xavfi; NAT ortida, lekin long polling uchun muammo emas |
| Hetzner CPX02 (1 vCPU, 1 GB, 20 GB NVMe, IPv4 kiritilgan) Helsinki | €5.49 + QQS (agar qo'llanilsa) | Yuqori | 1 GB RAM tor -> swap kerak |
| Hetzner CPX12 (1 vCPU, 2 GB, 40 GB) Helsinki | €9.99 | Yuqori | Byudjetni yeydi |
| Uzbekistan mahalliy VPS | # VERIFY | ? | Narx/sifat tekshirilmagan |
| Bepul tariflar (PaaS) | $0 | Uxlab qolish, cheklovlar | Long polling uchun noqulay, shartlar o'zgaruvchan |

Manba: https://www.hetzner.com/cloud/regular-performance/ (2026-11-30: CPX02 HEL1 €5.49/oy excl. VAT, "Price incl. IPv4"; backup "from €1.098/oy"). QQS (VAT) O'zbekistondagi jismoniy shaxs uchun qo'llanilishi — # VERIFY.

## Qaror
**Hetzner Cloud CPX02, Helsinki (HEL1)**, Ubuntu LTS, Docker + compose, 1 GB swap fayl.
- Dev/test: owner kompyuterida `docker compose` (bir xil image).
- Hetzner o'z backup xizmati yoqilmaydi; o'rniga ilovaning shifrlangan kunlik backupi (`ARCHITECTURE.md` 8-bo'lim) — arzonroq va provayderdan mustaqil.
- Xavfsizlik bazasi (devops-engineer): SSH faqat kalit, root login o'chiq, `ufw` faqat 22 (va IP allowlist ixtiyoriy), unattended-upgrades, `/health` faqat 127.0.0.1.
- Muqobil: agar Helsinki to'liq bo'lsa, FSN1/NBG1 (€6.49).

## Sabab
Eslatma va monitoring — mahsulotning yadrosi; o'z kompyuteri bunga ishonchli emas. CPX02 byudjetga sig'adi ($~6.4) va LLM/STT bilan birga jami ~$8-9. RAM 1 GB: bitta Python process + swap yetarli; matplotlib faqat hisobotda yuklanadi. Agar OOM kuzatilsa -> CPX12 ga bir buyruq bilan rescale (yangi ADR shart emas, COSTS yangilanadi).

## Oqibatlar
- Docker image slim bo'lishi kerak (`python:3.12-slim`, multi-stage).
- Konteyner memory limit 700 MB, `restart: unless-stopped`, healthcheck.
- Owner Hetzner akkaunti ochishi va to'lov kartasi bog'lashi kerak (`OPEN_QUESTIONS.md` Q10).
