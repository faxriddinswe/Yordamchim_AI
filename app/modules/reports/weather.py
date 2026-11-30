"""Open-Meteo ob-havo (kalitsiz).

Shartlar (https://open-meteo.com/en/terms, 2026-11-30 tekshirildi):
bepul API faqat NOMTIJORIY foydalanish, <10 000 so'rov/kun (5 000/soat, 600/daq), CC BY 4.0
(attribution: hisobotda "Open-Meteo.com" ko'rsatiladi). Bizda kuniga ~1-2 so'rov (kesh 1 soat).
Provayderga faqat koordinata ketadi (shaxsiy ma'lumot yo'q).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import UnitOfWork
from app.core.errors import ExternalServiceError
from app.core.models import CacheEntry
from app.core.repositories import dialect_insert
from app.modules.reports.http import JsonFetcher

log = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_LAT = 41.31  # Toshkent (S20)
DEFAULT_LON = 69.28
CACHE_TTL = timedelta(hours=1)

WMO_UZ: dict[int, str] = {
    0: "ochiq", 1: "asosan ochiq", 2: "qisman bulutli", 3: "bulutli",
    45: "tuman", 48: "qirovli tuman",
    51: "mayda yomg'ir", 53: "mayda yomg'ir", 55: "mayda yomg'ir",
    56: "muzlovchi mayda yomg'ir", 57: "muzlovchi mayda yomg'ir",
    61: "yengil yomg'ir", 63: "yomg'ir", 65: "kuchli yomg'ir",
    66: "muzlovchi yomg'ir", 67: "muzlovchi yomg'ir",
    71: "yengil qor", 73: "qor", 75: "kuchli qor", 77: "qor donalari",
    80: "yengil jala", 81: "jala", 82: "kuchli jala",
    85: "qor jalasi", 86: "kuchli qor jalasi",
    95: "momaqaldiroq", 96: "momaqaldiroq va do'l", 99: "kuchli momaqaldiroq va do'l",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class DayWeather:
    code: int
    tmax: float
    tmin: float
    precip_prob: int | None

    @property
    def description(self) -> str:
        return WMO_UZ.get(self.code, f"ob-havo kodi {self.code}")


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def parse_forecast(data: Any, day: date) -> DayWeather | None:
    """Kutilmagan shakl -> None (hisobot ob-havosiz chiqadi)."""
    try:
        daily = data["daily"]
        idx = list(daily["time"]).index(day.isoformat())
        code = _num(daily["weather_code"][idx])
        tmax = _num(daily["temperature_2m_max"][idx])
        tmin = _num(daily["temperature_2m_min"][idx])
        prob_raw = daily.get("precipitation_probability_max")
        prob = _num(prob_raw[idx]) if prob_raw is not None else None
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        return None
    if code is None or tmax is None or tmin is None:
        return None
    return DayWeather(int(code), tmax, tmin, None if prob is None else int(prob))


class WeatherService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        fetcher: JsonFetcher,
    ) -> None:
        self._factory = session_factory
        self._clock = clock
        self._fetcher = fetcher

    @staticmethod
    def _key(lat: float, lon: float, day: date) -> str:
        return f"weather:open-meteo:{lat:.2f}:{lon:.2f}:{day.isoformat()}"

    async def day(self, lat: float, lon: float, tz_name: str, day: date) -> DayWeather | None:
        key = self._key(lat, lon, day)
        now = self._clock.now_utc()
        async with UnitOfWork(self._factory) as uow:
            row = await uow.session.get(CacheEntry, key)
            if row is not None and row.expires_at > now:
                cached = row.value
                if isinstance(cached, dict):
                    return DayWeather(
                        int(cached["code"]),
                        float(cached["tmax"]),
                        float(cached["tmin"]),
                        cached.get("precip_prob"),
                    )
        try:
            data = await self._fetcher.get_json(
                FORECAST_URL,
                {
                    "latitude": f"{lat:.2f}",
                    "longitude": f"{lon:.2f}",
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                    "precipitation_probability_max",
                    "timezone": tz_name,
                    "forecast_days": "3",
                },
            )
        except ExternalServiceError as exc:
            log.warning("weather_failed", extra={"event": "weather.fail", "error_code": exc.code})
            return None
        w = parse_forecast(data, day)
        if w is None:
            log.warning("weather_bad_shape", extra={"event": "weather.bad_shape"})
            return None
        value = {"code": w.code, "tmax": w.tmax, "tmin": w.tmin, "precip_prob": w.precip_prob}
        async with UnitOfWork(self._factory) as uow:
            stmt = dialect_insert(uow.session, CacheEntry.__table__).values(
                key=key, value=value, expires_at=now + CACHE_TTL
            )
            await uow.session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["key"], set_={"value": value, "expires_at": now + CACHE_TTL}
                )
            )
        return w
