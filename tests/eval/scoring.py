"""Baholash: kutilgan natija bilan solishtirish va aniqlik hisoboti (matn + JSON).

Hisobot formati (`Report.render()`):
  task, model, n, sxemadan o'tgan %, exact % (barcha qat'iy maydonlar to'g'ri),
  maydon bo'yicha aniqlik, til bo'yicha exact, "jim xato" (noto'g'ri, lekin confidence>=0.8:
  foydalanuvchiga tasdiqsiz o'tib ketadigan xatolar - eng xavfli ko'rsatkich), xatolar ro'yxati,
  token va narx.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.llm.schemas.tasks import FinanceOutput, ReminderOutput

from tests.eval.cases import FinanceCase, ReminderCase

CONFIDENT = 0.8  # app: confidence < 0.8 => tasdiq so'raladi (ARCHITECTURE.md)


@dataclass(slots=True)
class CaseResult:
    id: str
    lang: str
    text: str
    valid: bool
    fields: dict[str, bool] = field(default_factory=dict)  # qat'iy maydonlar
    soft: dict[str, bool] = field(default_factory=dict)  # hisobotda ko'rsatiladi, exact'ga kirmaydi
    confidence: float | None = None
    diffs: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def exact(self) -> bool:
        return self.valid and all(self.fields.values())

    @property
    def silent_error(self) -> bool:
        return self.valid and not self.exact and (self.confidence or 0.0) >= CONFIDENT


def invalid_result(id_: str, lang: str, text: str, error: str) -> CaseResult:
    return CaseResult(id_, lang, text, valid=False, error=error)


def score_reminder(case: ReminderCase, out: ReminderOutput) -> CaseResult:
    got_due = out.due_local.strftime("%Y-%m-%dT%H:%M") if out.due_local else None
    fields = {
        "due": got_due == case.due,
        "time_specified": out.time_specified == case.time_specified,
        "recurrence": (
            out.recurrence == case.recurrence
            and out.recurrence_interval == case.interval
            and sorted(out.recurrence_weekdays) == sorted(case.weekdays)
        ),
    }
    soft = {
        "text": (not case.keywords) or any(k in out.text.casefold() for k in case.keywords),
        "tz": out.tz == "Asia/Tashkent",
    }
    res = CaseResult(case.id, case.lang, case.text, True, fields, soft, out.confidence)
    if not fields["due"]:
        res.diffs.append(f"due: kutilgan {case.due}, olingan {got_due}")
    if not fields["time_specified"]:
        res.diffs.append(f"time_specified: kutilgan {case.time_specified}")
    if not fields["recurrence"]:
        res.diffs.append(
            f"recurrence: kutilgan {case.recurrence}/{case.interval}/{sorted(case.weekdays)}, "
            f"olingan {out.recurrence}/{out.recurrence_interval}/{sorted(out.recurrence_weekdays)}"
        )
    if not soft["text"]:
        res.diffs.append(f"text(soft): {out.text!r} kalit so'zlarni o'z ichiga olmaydi")
    return res


def score_finance(case: FinanceCase, out: FinanceOutput) -> CaseResult:
    fields = {
        "kind": out.kind == case.kind,
        "total": out.total() == case.total,
        "currency": out.currency == case.currency,
    }
    res = CaseResult(case.id, case.lang, case.text, True, fields, {}, out.confidence)
    if not fields["kind"]:
        res.diffs.append(f"kind: kutilgan {case.kind}, olingan {out.kind}")
    if not fields["total"]:
        res.diffs.append(f"total: kutilgan {case.total}, olingan {out.total()}")
    if not fields["currency"]:
        res.diffs.append(f"currency: kutilgan {case.currency}, olingan {out.currency}")
    return res


def _pct(ok: int, n: int) -> float:
    return round(100.0 * ok / n, 1) if n else 0.0


@dataclass(slots=True)
class Report:
    task: str
    model: str
    results: list[CaseResult]
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # None: o'lchanmagan (fake)

    def summary(self) -> dict[str, Any]:
        n = len(self.results)
        valid = [r for r in self.results if r.valid]
        field_names = sorted({k for r in valid for k in r.fields})
        soft_names = sorted({k for r in valid for k in r.soft})
        by_lang: dict[str, list[CaseResult]] = defaultdict(list)
        for r in self.results:
            by_lang[r.lang].append(r)
        return {
            "task": self.task,
            "model": self.model,
            "n": n,
            "schema_valid_pct": _pct(len(valid), n),
            "exact_pct": _pct(sum(r.exact for r in self.results), n),
            "field_pct": {
                f: _pct(sum(r.fields.get(f, False) for r in valid), len(valid)) for f in field_names
            },
            "soft_pct": {
                f: _pct(sum(r.soft.get(f, False) for r in valid), len(valid)) for f in soft_names
            },
            "lang_exact_pct": {
                lang: _pct(sum(r.exact for r in rs), len(rs))
                for lang, rs in sorted(by_lang.items())
            },
            "silent_errors": [r.id for r in self.results if r.silent_error],
            "failures": [
                {
                    "id": r.id,
                    "text": r.text,
                    "diffs": r.diffs,
                    "error": r.error,
                    "confidence": r.confidence,
                }
                for r in self.results
                if not r.exact
            ],
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": self.cost_usd,
        }

    def render(self) -> str:
        s = self.summary()
        lines = [
            f"== {s['task']} | model={s['model']} | n={s['n']} ==",
            f"schema valid : {s['schema_valid_pct']}%",
            f"exact        : {s['exact_pct']}%",
            "fields       : " + ", ".join(f"{k}={v}%" for k, v in s["field_pct"].items()),
            "soft         : " + ", ".join(f"{k}={v}%" for k, v in s["soft_pct"].items()),
            "by language  : " + ", ".join(f"{k}={v}%" for k, v in s["lang_exact_pct"].items()),
            f"silent errors (wrong, conf>={CONFIDENT}): "
            f"{len(s['silent_errors'])} {s['silent_errors']}",
            f"tokens in/out: {s['input_tokens']}/{s['output_tokens']}  cost_usd: {s['cost_usd']}",
        ]
        for f in s["failures"]:
            detail = f["error"] or "; ".join(f["diffs"])
            lines.append(f"  FAIL {f['id']} {f['text']!r}: {detail} (conf={f['confidence']})")
        return "\n".join(lines)
