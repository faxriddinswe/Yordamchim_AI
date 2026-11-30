"""Barcha ORM modellarini yig'uvchi modul (Alembic autogenerate va testlar uchun).

Yangi modul modeli qo'shilganda shu yerga import qo'shing.
"""

from app.core import models as core_models
from app.core.db import Base

__all__ = ["Base", "core_models"]
