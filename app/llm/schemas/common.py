from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Confidence = Annotated[float, Field(ge=0, le=1)]


class LLMModel(BaseModel):
    """Barcha chiqish sxemalari uchun asos: ortiqcha maydon taqiqlangan."""

    model_config = ConfigDict(extra="forbid")
