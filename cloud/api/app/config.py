"""Configuration from environment variables (12-factor).

Secrets are server-side only and are never logged. See ``.env.example``.
"""

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    environment: str
    supabase_url: str
    supabase_jwks_url: str
    jwt_audience: str
    jwt_issuer: str
    jwt_algorithms: tuple[str, ...] = ("RS256", "ES256")
    jwt_leeway_seconds: int = 10


def _required(value: str, name: str) -> str:
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


@lru_cache
def get_settings() -> Settings:
    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    issuer = os.getenv("SUPABASE_JWT_ISSUER", "") or (
        f"{supabase_url}/auth/v1" if supabase_url else ""
    )
    jwks_url = os.getenv("SUPABASE_JWKS_URL", "") or (
        f"{issuer}/.well-known/jwks.json" if issuer else ""
    )
    return Settings(
        environment=os.getenv("ENVIRONMENT", "development"),
        supabase_url=_required(supabase_url, "SUPABASE_URL"),
        supabase_jwks_url=_required(jwks_url, "SUPABASE_JWKS_URL"),
        jwt_audience=os.getenv("SUPABASE_JWT_AUDIENCE", "authenticated"),
        jwt_issuer=_required(issuer, "SUPABASE_JWT_ISSUER"),
        jwt_algorithms=tuple(
            alg.strip()
            for alg in os.getenv("SUPABASE_JWT_ALGORITHMS", "RS256,ES256").split(",")
            if alg.strip()
        ),
        jwt_leeway_seconds=int(os.getenv("SUPABASE_JWT_LEEWAY_SECONDS", "10")),
    )
