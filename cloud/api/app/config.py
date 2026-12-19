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


def _csv_env(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(item.strip() for item in raw.split(",") if item.strip())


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
    rate_limit_backend: str = "memory"
    max_request_body_bytes: int = 1_048_576

    # AI providers (server-only keys). Order is the fallback order.
    llm_provider_order: tuple[str, ...] = ("gemini", "groq")
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 1
    llm_retry_backoff_seconds: float = 0.25
    llm_provider_cooldown_seconds: float = 60.0
    llm_max_output_tokens: int = 1024
    llm_temperature: float = 0.4
    llm_daily_requests_per_user: int = 200

    # Conversation context and memory.
    context_max_messages: int = 20
    context_token_budget: int = 6_000
    context_chars_per_token: int = 4
    memory_context_limit: int = 5
    memory_context_max_chars: int = 2_000
    memory_auto_max_chars: int = 500
    memory_min_confidence: float = 0.5

    # Push delivery (M9). Without FCM credentials, notifications stay in-app.
    fcm_project_id: str = ""
    fcm_service_account_json: str = ""
    push_batch_size: int = 20
    push_max_attempts: int = 5
    push_backoff_seconds: int = 30
    push_max_backoff_seconds: int = 3_600
    push_lease_seconds: int = 120

    # Proactive intelligence (M12).
    proactive_batch_size: int = 10
    proactive_min_interval_minutes: int = 15
    proactive_max_per_run: int = 10
    proactive_calendar_horizon_days: int = 7

    # Multi-agent orchestration (M13).
    agent_batch_size: int = 5
    agent_max_calls: int = 6
    agent_step_max_tokens: int = 600
    agent_max_output_tokens: int = 2_400
    agent_lease_seconds: int = 120
    agent_memory_limit: int = 3

    # Long-running projects (M14).
    project_batch_size: int = 5
    project_lease_seconds: int = 180

    # Google Calendar / Gmail integration (M10). Server-only.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_redirect_uri: str = ""
    integration_token_key: str = ""
    integration_oauth_state_ttl_seconds: int = 600

    # Privacy lifecycle (M16).
    supabase_service_role_key: str = ""
    privacy_export_max_rows: int = 1_000

    # Workflow execution (M4B).
    workflow_lease_seconds: int = 900
    workflow_recovery_limit: int = 5
    workflow_max_attempts: int = 3
    approval_ttl_seconds: int = 86_400
    internal_worker_secret: str = ""

    # Internal dispatch signing (M4C). The same server-side secret may be
    # supplied by INTERNAL_DISPATCH_SECRET or INTERNAL_WORKER_SECRET.
    dispatch_hmac_secret: str = ""
    dispatch_timestamp_tolerance_seconds: int = 300
    dispatch_replay_ttl_seconds: int = 600
    dispatch_batch_size: int = 10
    automation_max_catch_up: int = 3
    notification_retention_days: int = 90
    device_command_retention_days: int = 30
    occurrence_retention_days: int = 90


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
        jwt_algorithms=_csv_env("SUPABASE_JWT_ALGORITHMS", "RS256,ES256"),
        jwt_leeway_seconds=_int_env("SUPABASE_JWT_LEEWAY_SECONDS", 10),
        database_url=os.getenv("DATABASE_URL", ""),
        db_pool_min_size=_int_env("DB_POOL_MIN_SIZE", 1),
        db_pool_max_size=_int_env("DB_POOL_MAX_SIZE", 5),
        db_command_timeout=_float_env("DB_COMMAND_TIMEOUT_SECONDS", 10.0),
        db_acquire_timeout=_float_env("DB_ACQUIRE_TIMEOUT_SECONDS", 5.0),
        db_statement_cache_size=_int_env("DB_STATEMENT_CACHE_SIZE", 0),
        db_retry_seconds=_float_env("DB_RETRY_SECONDS", 5.0),
        rate_limit_per_minute=_int_env("RATE_LIMIT_PER_MINUTE", 120),
        rate_limit_backend=os.getenv("RATE_LIMIT_BACKEND", "memory"),
        max_request_body_bytes=_int_env("MAX_REQUEST_BODY_BYTES", 1_048_576),
        llm_provider_order=_csv_env("LLM_PROVIDER_ORDER", "gemini,groq"),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        gemini_base_url=os.getenv(
            "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
        ),
        groq_api_key=os.getenv("GROQ_API_KEY", ""),
        groq_model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        groq_base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        llm_timeout_seconds=_float_env("LLM_TIMEOUT_SECONDS", 30.0),
        llm_max_retries=_int_env("LLM_MAX_RETRIES", 1),
        llm_retry_backoff_seconds=_float_env("LLM_RETRY_BACKOFF_SECONDS", 0.25),
        llm_provider_cooldown_seconds=_float_env("LLM_PROVIDER_COOLDOWN_SECONDS", 60.0),
        llm_max_output_tokens=_int_env("LLM_MAX_OUTPUT_TOKENS", 1024),
        llm_temperature=_float_env("LLM_TEMPERATURE", 0.4),
        llm_daily_requests_per_user=_int_env("LLM_DAILY_REQUESTS_PER_USER", 200),
        context_max_messages=_int_env("CONTEXT_MAX_MESSAGES", 20),
        context_token_budget=_int_env("CONTEXT_TOKEN_BUDGET", 6_000),
        context_chars_per_token=_int_env("CONTEXT_CHARS_PER_TOKEN", 4),
        memory_context_limit=_int_env("MEMORY_CONTEXT_LIMIT", 5),
        memory_context_max_chars=_int_env("MEMORY_CONTEXT_MAX_CHARS", 2_000),
        memory_auto_max_chars=_int_env("MEMORY_AUTO_MAX_CHARS", 500),
        memory_min_confidence=_float_env("MEMORY_MIN_CONFIDENCE", 0.5),
        fcm_project_id=os.getenv("FCM_PROJECT_ID", ""),
        fcm_service_account_json=os.getenv("FCM_SERVICE_ACCOUNT_JSON", ""),
        push_batch_size=_int_env("PUSH_BATCH_SIZE", 20),
        push_max_attempts=_int_env("PUSH_MAX_ATTEMPTS", 5),
        push_backoff_seconds=_int_env("PUSH_BACKOFF_SECONDS", 30),
        push_max_backoff_seconds=_int_env("PUSH_MAX_BACKOFF_SECONDS", 3_600),
        push_lease_seconds=_int_env("PUSH_LEASE_SECONDS", 120),
        proactive_batch_size=_int_env("PROACTIVE_BATCH_SIZE", 10),
        proactive_min_interval_minutes=_int_env("PROACTIVE_MIN_INTERVAL_MINUTES", 15),
        proactive_max_per_run=_int_env("PROACTIVE_MAX_PER_RUN", 10),
        proactive_calendar_horizon_days=_int_env("PROACTIVE_CALENDAR_HORIZON_DAYS", 7),
        agent_batch_size=_int_env("AGENT_BATCH_SIZE", 5),
        agent_max_calls=_int_env("AGENT_MAX_CALLS", 4),
        agent_step_max_tokens=_int_env("AGENT_STEP_MAX_TOKENS", 600),
        agent_max_output_tokens=_int_env("AGENT_MAX_OUTPUT_TOKENS", 2_400),
        agent_lease_seconds=_int_env("AGENT_LEASE_SECONDS", 120),
        agent_memory_limit=_int_env("AGENT_MEMORY_LIMIT", 3),
        project_batch_size=_int_env("PROJECT_BATCH_SIZE", 5),
        project_lease_seconds=_int_env("PROJECT_LEASE_SECONDS", 180),
        google_oauth_client_id=os.getenv("GOOGLE_OAUTH_CLIENT_ID", ""),
        google_oauth_client_secret=os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", ""),
        google_oauth_redirect_uri=os.getenv("GOOGLE_OAUTH_REDIRECT_URI", ""),
        integration_token_key=os.getenv("INTEGRATION_TOKEN_KEY", ""),
        integration_oauth_state_ttl_seconds=_int_env("INTEGRATION_OAUTH_STATE_TTL_SECONDS", 600),
        supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""),
        privacy_export_max_rows=_int_env("PRIVACY_EXPORT_MAX_ROWS", 1_000),
        workflow_lease_seconds=_int_env("WORKFLOW_LEASE_SECONDS", 900),
        workflow_recovery_limit=_int_env("WORKFLOW_RECOVERY_LIMIT", 5),
        workflow_max_attempts=_int_env("WORKFLOW_MAX_ATTEMPTS", 3),
        approval_ttl_seconds=_int_env("APPROVAL_TTL_SECONDS", 86_400),
        internal_worker_secret=(
            os.getenv("INTERNAL_WORKER_SECRET", "") or os.getenv("INTERNAL_DISPATCH_SECRET", "")
        ),
        dispatch_hmac_secret=(
            os.getenv("INTERNAL_DISPATCH_SECRET", "") or os.getenv("INTERNAL_WORKER_SECRET", "")
        ),
        dispatch_timestamp_tolerance_seconds=_int_env("DISPATCH_TIMESTAMP_TOLERANCE_SECONDS", 300),
        dispatch_replay_ttl_seconds=_int_env("DISPATCH_REPLAY_TTL_SECONDS", 600),
        dispatch_batch_size=_int_env("DISPATCH_BATCH_SIZE", 10),
        automation_max_catch_up=_int_env("AUTOMATION_MAX_CATCH_UP", 3),
        notification_retention_days=_int_env("NOTIFICATION_RETENTION_DAYS", 90),
        device_command_retention_days=_int_env("DEVICE_COMMAND_RETENTION_DAYS", 30),
        occurrence_retention_days=_int_env("OCCURRENCE_RETENTION_DAYS", 90),
    )
