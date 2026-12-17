"""Configuration from environment variables (12-factor).

Secrets are server-side only and are never logged. See ``.env.example``.
"""

import os
from dataclasses import dataclass
from functools import lru_cache


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    environment: str
    supabase_url: str
    supabase_jwks_url: str
    jwt_audience: str
    jwt_issuer: str
    jwt_algorithms: tuple[str, ...] = ("RS256", "ES256")
    jwt_leeway_seconds: int = 10

    # Database (server-only).
    database_url: str = ""
    db_pool_min_size: int = 1
    db_pool_max_size: int = 5
    db_command_timeout: float = 10.0
    db_acquire_timeout: float = 5.0
    db_statement_cache_size: int = 0
    db_retry_seconds: float = 5.0

    # Request guardrails.
    rate_limit_per_minute: int = 120
    max_request_body_bytes: int = 1_048_576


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
        jwt_leeway_seconds=_int_env("SUPABASE_JWT_LEEWAY_SECONDS", 10),
        database_url=os.getenv("DATABASE_URL", ""),
        db_pool_min_size=_int_env("DB_POOL_MIN_SIZE", 1),
        db_pool_max_size=_int_env("DB_POOL_MAX_SIZE", 5),
        db_command_timeout=_float_env("DB_COMMAND_TIMEOUT_SECONDS", 10.0),
        db_acquire_timeout=_float_env("DB_ACQUIRE_TIMEOUT_SECONDS", 5.0),
        db_statement_cache_size=_int_env("DB_STATEMENT_CACHE_SIZE", 0),
        db_retry_seconds=_float_env("DB_RETRY_SECONDS", 5.0),
        rate_limit_per_minute=_int_env("RATE_LIMIT_PER_MINUTE", 120),
        max_request_body_bytes=_int_env("MAX_REQUEST_BODY_BYTES", 1_048_576),
    )
