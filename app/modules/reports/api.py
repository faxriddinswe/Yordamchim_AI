"""reports modulining public interfeysi."""

from app.modules.reports.http import AiohttpJsonFetcher, JsonFetcher
from app.modules.reports.jobs import ReportRunner, register_report_jobs
from app.modules.reports.providers import (
    ReportBuilder,
    ReportContext,
    ReportKind,
    Section,
    SectionProvider,
)
from app.modules.reports.sections import (
    TodayRemindersSection,
    TomorrowRemindersSection,
    UnfinishedRemindersSection,
    WeatherSection,
)
from app.modules.reports.settings import ReportSettings
from app.modules.reports.weather import DayWeather, WeatherService

__all__ = [
    "AiohttpJsonFetcher",
    "DayWeather",
    "JsonFetcher",
    "ReportBuilder",
    "ReportContext",
    "ReportKind",
    "ReportRunner",
    "ReportSettings",
    "Section",
    "SectionProvider",
    "TodayRemindersSection",
    "TomorrowRemindersSection",
    "UnfinishedRemindersSection",
    "WeatherSection",
    "WeatherService",
    "register_report_jobs",
]
