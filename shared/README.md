# Shared

Cross-service definitions that must not drift.

```
shared/
└── contracts/    Canonical JSON Schemas + fixtures (see contracts/README.md)
```

M1 establishes `shared/contracts/api/health.schema.json` and
`me.schema.json` with valid/invalid fixtures; M2 extends `me.schema.json` with
the profile and adds `error.schema.json`. Python models are checked against
them in `cloud/api/tests/test_contracts.py`. TypeScript types will be generated
from the same schemas when the first Edge Function exists (M4).

Rules: one source of truth per contract; schema changes are versioned and
reviewed together with every consumer.
