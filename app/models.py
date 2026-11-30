"""Barcha ORM modellarini yig'uvchi modul (Alembic autogenerate va testlar uchun).

Yangi modul modeli qo'shilganda shu yerga import qo'shing.
"""

from app.core import models as core_models
from app.core.db import Base
from app.modules.finance import models as finance_models
from app.modules.gmail import models as gmail_models
from app.modules.notes import models as notes_models
from app.modules.reminders import models as reminder_models
from app.scheduler import models as scheduler_models

__all__ = [
    "Base",
    "core_models",
    "finance_models",
    "gmail_models",
    "notes_models",
    "reminder_models",
    "scheduler_models",
]
