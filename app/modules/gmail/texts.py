"""Gmail matnlari (o'zbekcha, oddiy matn, parse_mode yo'q). Mazmun: faqat sender/subject/xulosa."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.tz import to_local
from app.modules.gmail.text import domain_of, parse_sender, strip_urls

REAUTH_ALERT = (
    "Gmail ulanishi uzildi (Google tokeni yaroqsiz: muddati tugagan yoki ruxsat bekor qilingan). "
    "Qayta ulang: /gmail connect"
)
REAUTH_LINE = "Gmail qayta ulanishi kerak: /gmail connect"


UNVERIFIED_MARK = "[tasdiqlanmagan jo'natuvchi]"


def short_sender(raw: str) -> str:
    """`Ism (domen[.]uz)`: faqat display name aldamchi bo'lishi mumkin (P34-M3). Domen defang
    qilinadi (`[.]`): Telegram yalang'och domenni havolaga aylantirmasin (P34-M2)."""
    name, addr = parse_sender(raw)
    name = strip_urls(name).strip()
    dom = domain_of(addr).replace(".", "[.]") if addr else ""
    if name and dom:
        return f"{name[:40]} ({dom[:40]})"
    return (name or dom or "noma'lum")[:60]


def important_notification(sender: str, subject: str, summary: str, tag: str | None) -> str:
    head = "Muhim xat"
    if tag == "job_reply":
        head = "Ish bo'yicha javob/taklif"
    parts = [f"{head}: {short_sender(sender)}", subject[:150]]
    if summary and summary != subject:
        parts.append(summary[:200])
    return "\n".join(p for p in parts if p)


def more_important(n: int) -> str:
    return f"Yana {n} ta muhim xat bor (ertalabki hisobotda)."


def status_text(
    *,
    connected: bool,
    state: str,
    email_masked: str | None,
    last_synced: datetime | None,
    tz: ZoneInfo,
    counts: dict[str, int],
    last_error: str | None,
) -> str:
    if not connected:
        return "Gmail ulanmagan. Ulash: /gmail connect"
    lines = [
        f"Gmail: {'ulangan' if state == 'connected' else 'QAYTA ULASH KERAK'}"
        + (f" ({email_masked})" if email_masked else ""),
    ]
    if last_synced is not None:
        lines.append(f"Oxirgi sinx: {to_local(last_synced, tz):%Y-%m-%d %H:%M}")
    else:
        lines.append("Oxirgi sinx: hali yo'q")
    lines.append(
        "Oxirgi 24 soat: muhim {important}, boshqa {other}, e'tiborsiz {ignore}, "
        "xavfsizlik/bank (ko'rsatilmaydi) {sensitive}".format(**counts)
    )
    if last_error:
        lines.append(f"Oxirgi xato kodi: {last_error}")
    if state != "connected":
        lines.append("Qayta ulash: /gmail connect")
    return "\n".join(lines)


def connect_instructions(url: str, ttl_minutes: int) -> str:
    return (
        "Gmail ulash (faqat o'qish ruxsati):\n"
        f"1) Havolani brauzerda oching va ruxsat bering:\n{url}\n"
        "2) Brauzer oxirida 'sayt ochilmadi' (127.0.0.1) deydi: bu NORMAL.\n"
        "3) Brauzer manzil qatoridagi TO'LIQ manzilni (http://127.0.0.1:...code=...) nusxalab, "
        f"shu yerga /gmail code <manzil> ko'rinishida yuboring ({ttl_minutes} daqiqa ichida).\n"
        "Xabarni yuborgach uni chatdan o'chiring."
    )
