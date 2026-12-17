# Cloud API

FastAPI service - the trusted server boundary of BLITZ.

M1 delivers the skeleton:

```
app/
├── main.py            FastAPI app: /health (public), /v1/me (authenticated)
├── config.py          Environment-based settings (server secrets only)
├── auth.py            Supabase JWT verification (JWKS, iss, aud, exp, sub)
└── contracts/         Typed HTTP response models
tests/                 pytest suite (auth, HTTP surface, contract drift)
```

Run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
ruff check .
uvicorn app.main:app --reload
```

The service holds server-only secrets (Supabase service role, AI provider
keys). Never expose them to the Android client. All durable state lives in
Supabase PostgreSQL; the process is stateless.

Next (M2): conversations/messages endpoints, the Chief direct route and the
`LLMProvider` adapters - see `docs/development-roadmap.md`.
