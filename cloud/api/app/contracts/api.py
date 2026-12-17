"""HTTP response contracts.

The canonical JSON Schemas live in ``shared/contracts/api``. The contract
tests assert that these models and the schemas agree on a fixture corpus.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    """Liveness response of the BLITZ API."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    service: str
    version: str


class MeResponse(BaseModel):
    """Identity of the authenticated caller, derived only from the JWT."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    email: str | None = None
    role: str
