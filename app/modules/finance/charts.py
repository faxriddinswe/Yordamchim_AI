"""Hisobot diagrammasi (PNG baytlar). Headless: Agg, pyplot ISHLATILMAYDI (global holat yo'q).

- Faqat kategoriya nomlari va jamilar; izoh matni/yozuv tafsilotlari/ID'lar diagrammada YO'Q.
- Read-only konteyner: MPLCONFIGDIR `/tmp` ichida (import'dan oldin o'rnatiladi, agar berilmagan).
- Event loop'ni bloklamaslik uchun `render_chart` thread executor'da ishlaydi.
- matplotlib kech import qilinadi (bot start vaqti/xotirasi uchun).
"""

from __future__ import annotations

import asyncio
import io
import os
import tempfile
import threading
from datetime import date

from app.modules.finance.schemas import FinanceReport

os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "mplconfig"))

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
TOP_CATEGORIES = 7
_LOCK = threading.Lock()  # matplotlib font keshi/Figure yaratish: bir vaqtda bitta render

_BAR = "#4C78A8"
_BAR_ALT = "#9ECAE9"


def _scale(max_minor: int, currency: str) -> tuple[float, str]:
    """(bo'luvchi, o'q yorlig'i): UZS uchun 'ming so'm', 'mln so'm'; boshqalarda asosiy birlik."""
    major = max_minor / 100
    if currency == "UZS":
        if major >= 5_000_000:
            return 100 * 1_000_000, "mln so'm"
        return 100 * 1_000, "ming so'm"
    return 100, currency


def render_chart_sync(report: FinanceReport) -> bytes | None:
    """None = chiziladigan chiqim yo'q."""
    if report.expense_minor <= 0:
        return None
    with _LOCK:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        fig = Figure(figsize=(9, 4.6), dpi=110)
        FigureCanvasAgg(fig)
        ax1, ax2 = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1.1, 1.4]})

        top = report.by_category[:TOP_CATEGORIES]
        rest = sum(c.amount_minor for c in report.by_category[TOP_CATEGORIES:])
        labels = [c.name for c in top] + (["Boshqalar"] if rest else [])
        values = [c.amount_minor for c in top] + ([rest] if rest else [])
        div, unit = _scale(max(values), report.currency)
        ypos = list(range(len(values)))
        ax1.barh(ypos, [v / div for v in values], color=_BAR)
        ax1.set_yticks(ypos)
        ax1.set_yticklabels(labels, fontsize=8)
        ax1.invert_yaxis()
        ax1.set_xlabel(unit, fontsize=8)
        ax1.set_title("Chiqim: kategoriyalar", fontsize=10)
        ax1.tick_params(axis="x", labelsize=8)

        days = sorted(report.daily_expense)
        dvals = [report.daily_expense[d] for d in days]
        ddiv, dunit = _scale(max(dvals) if dvals else 1, report.currency)
        ax2.bar(range(len(days)), [v / ddiv for v in dvals], color=_BAR_ALT)
        step = 1 if len(days) <= 10 else max(1, len(days) // 8)
        ticks = list(range(0, len(days), step))
        ax2.set_xticks(ticks)
        ax2.set_xticklabels([_day_label(days[i]) for i in ticks], fontsize=8, rotation=45)
        ax2.set_ylabel(dunit, fontsize=8)
        ax2.set_title("Kunlik chiqim", fontsize=10)
        ax2.tick_params(axis="y", labelsize=8)

        name = "Haftalik" if report.kind == "week" else "Oylik"
        fig.suptitle(
            f"{name} hisobot {_day_label(report.start)} - {_day_label(report.end)}", fontsize=11
        )
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        return buf.getvalue()


def _day_label(d: date) -> str:
    return f"{d.day:02d}.{d.month:02d}"


async def render_chart(report: FinanceReport) -> bytes | None:
    return await asyncio.get_running_loop().run_in_executor(None, render_chart_sync, report)
