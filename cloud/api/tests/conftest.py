"""Shared pytest fixtures.

Database tests run against a real PostgreSQL server started by the
``pgserver`` dev dependency (or an admin DSN in ``TEST_DATABASE_URL``). This is
PostgreSQL-compatible verification with a minimal Supabase auth emulation -
not a run of the Supabase stack. Supabase-specific verification happens in the
Database CI workflow (``supabase/tests/rls_isolation.sql``).
"""

import asyncio
import os
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import jwt
import pytest
from asgi_lifespan import LifespanManager
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import Settings
from app.db import Database
from app.main import create_app
from tests.fakes import make_router

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"

TEST_SUPABASE_URL = "https://test.supabase.co"
TEST_ISSUER = f"{TEST_SUPABASE_URL}/auth/v1"
TEST_JWKS_URL = f"{TEST_ISSUER}/.well-known/jwks.json"

USER_INSERT_SQL = """
insert into auth.users (
  instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
  raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
  confirmation_token, email_change, email_change_token_new, recovery_token
) values (
  '00000000-0000-0000-0000-000000000000', $1, 'authenticated', 'authenticated',
  $2, '', now(), '{"provider":"email","providers":["email"]}', '{}',
  now(), now(), '', '', '', ''
)
"""

# Minimal Supabase auth surface used by the migrations and the API.
BOOTSTRAP_SQL = """
create schema if not exists auth;

create table if not exists auth.users (
  instance_id uuid default '00000000-0000-0000-0000-000000000000',
  id uuid primary key,
  aud text default 'authenticated',
  role text default 'authenticated',
  email text,
  encrypted_password text default '',
  email_confirmed_at timestamptz,
  raw_app_meta_data jsonb default '{}',
  raw_user_meta_data jsonb default '{}',
  created_at timestamptz default now(),
  updated_at timestamptz default now(),
  confirmation_token text default '',
  email_change text default '',
  email_change_token_new text default '',
  recovery_token text default ''
);

create or replace function auth.uid()
returns uuid
language sql
stable
as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;

grant usage on schema auth to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;

alter default privileges in schema public
  grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public
  grant all on sequences to anon, authenticated, service_role;
alter default privileges in schema public
  grant all on functions to anon, authenticated, service_role;
"""


async def _bootstrap(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        for role, attributes in (
            ("anon", "nologin"),
            ("authenticated", "nologin"),
            ("service_role", "nologin bypassrls"),
        ):
            exists = await conn.fetchval("select 1 from pg_roles where rolname = $1", role)
            if not exists:
                await conn.execute(f"create role {role} {attributes}")
        await conn.execute(BOOTSTRAP_SQL)
        for migration in sorted(MIGRATIONS_DIR.glob("*.sql")):
            await conn.execute(migration.read_text(encoding="utf-8"))
    finally:
        await conn.close()


# ---------------------------------------------------------------------------
# Real PostgreSQL (pgserver) or an externally provided admin DSN
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def pg_admin_dsn():
    override = os.environ.get("TEST_DATABASE_URL")
    if override:
        yield override
        return
    import pgserver

    data_dir = Path(os.environ.get("TEMP", "/tmp")) / "blitz-pgserver"
    server = pgserver.get_server(str(data_dir))
    yield server.get_uri()


@pytest.fixture(scope="session")
def migrated_dsn(pg_admin_dsn) -> str:
    """A dedicated, migrated test database on the local server."""
    parts = urlsplit(pg_admin_dsn)
    dbname = f"blitz_test_{uuid.uuid4().hex[:8]}"

    async def admin(command: str) -> None:
        conn = await asyncpg.connect(pg_admin_dsn)
        try:
            await conn.execute(command)
        finally:
            await conn.close()

    asyncio.run(admin(f'create database "{dbname}"'))
    test_dsn = urlunsplit((parts.scheme, parts.netloc, f"/{dbname}", parts.query, parts.fragment))
    asyncio.run(_bootstrap(test_dsn))

    yield test_dsn

    asyncio.run(admin(f'drop database if exists "{dbname}" with (force)'))


@pytest.fixture
async def clean_database(migrated_dsn):
    """Truncate all user data before a DB-backed test."""
    conn = await asyncpg.connect(migrated_dsn)
    try:
        await conn.execute("truncate table auth.users cascade")
    finally:
        await conn.close()


@pytest.fixture
async def users(migrated_dsn, clean_database) -> dict[str, uuid.UUID]:
    ids = {"alice": uuid.uuid4(), "bob": uuid.uuid4()}
    conn = await asyncpg.connect(migrated_dsn)
    try:
        for name, user_id in ids.items():
            await conn.execute(USER_INSERT_SQL, user_id, f"{name}@example.com")
    finally:
        await conn.close()
    return ids


@pytest.fixture
async def db(migrated_dsn, clean_database):
    database = Database(migrated_dsn, min_size=1, max_size=2, retry_seconds=0)
    await database.start()
    yield database
    await database.close()


# ---------------------------------------------------------------------------
# JWT fixtures (real RSA keys and signatures)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def rsa_private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def rsa_public_key(rsa_private_key):
    return rsa_private_key.public_key()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        environment="test",
        supabase_url=TEST_SUPABASE_URL,
        supabase_jwks_url=TEST_JWKS_URL,
        jwt_audience="authenticated",
        jwt_issuer=TEST_ISSUER,
    )


@pytest.fixture
def api_settings(migrated_dsn, settings) -> Settings:
    return replace(settings, database_url=migrated_dsn, db_retry_seconds=0)


@pytest.fixture
def fake_jwks(monkeypatch, rsa_public_key):
    """Replace only the key source; real signature verification still runs."""

    class FakeJwksClient:
        def get_signing_key_from_jwt(self, token: str):
            return SimpleNamespace(key=rsa_public_key, algorithm_name="RS256")

    monkeypatch.setattr("app.auth._jwks_client", lambda url: FakeJwksClient())


@pytest.fixture
def make_token(rsa_private_key) -> Callable[..., str]:
    def _make(
        *,
        sub: str | None = str(uuid.uuid4()),
        aud: str = "authenticated",
        iss: str = TEST_ISSUER,
        expires_in: timedelta = timedelta(minutes=5),
        algorithm: str = "RS256",
        kid: str = "test-key",
        signing_key=None,
        extra_claims: dict | None = None,
    ) -> str:
        now = datetime.now(UTC)
        payload = {
            "sub": sub,
            "aud": aud,
            "iss": iss,
            "iat": now,
            "exp": now + expires_in,
            "role": "authenticated",
            "email": "alice@example.com",
            **(extra_claims or {}),
        }
        if sub is None:
            payload.pop("sub")
        key = None if algorithm == "none" else (signing_key or rsa_private_key)
        return jwt.encode(payload, key, algorithm=algorithm, headers={"kid": kid})

    return _make


@pytest.fixture
def auth_headers(make_token):
    def _make(user_id: uuid.UUID, **token_kwargs) -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(sub=str(user_id), **token_kwargs)}"}

    return _make


# ---------------------------------------------------------------------------
# Application client
# ---------------------------------------------------------------------------


@pytest.fixture
def app(api_settings):
    return create_app(settings=api_settings)


@pytest.fixture
async def client(app, clean_database):
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as http_client:
            yield http_client


@pytest.fixture
def chat_client_factory(api_settings):
    """Build an app + client with a scripted provider router."""

    @asynccontextmanager
    async def _factory(*providers, settings=None, rate_limiter=None):
        app = create_app(
            settings=settings or api_settings,
            llm_router=make_router(*providers),
            rate_limiter=rate_limiter,
        )
        async with LifespanManager(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as http_client:
                yield http_client

    return _factory


@pytest.fixture
async def api_client_factory(api_settings, clean_database):
    """Build an app + client with arbitrary create_app kwargs."""

    @asynccontextmanager
    async def _factory(**kwargs):
        kwargs.setdefault("settings", api_settings)
        application = create_app(**kwargs)
        async with LifespanManager(application):
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as http_client:
                yield http_client

    return _factory
