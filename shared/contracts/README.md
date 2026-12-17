# Shared contracts

Canonical, language-neutral contracts consumed by Python, TypeScript and
(later) Kotlin. This directory is the single source of truth; no service keeps
a hand-maintained copy.

## Layout

```
shared/contracts/
├── api/                      HTTP response/request contracts
│   ├── health.schema.json
│   └── fixtures/health/
│       ├── valid/*.json
│       └── invalid/*.json
├── tools/                    Tool input/output contracts (from M3)
└── README.md
```

## Canonical format

JSON Schema 2020-12. Every contract has:

- a `$id` matching its path,
- `"additionalProperties": false` for closed objects,
- explicit `required` fields,
- a `title` and `description`,
- at least one valid and one invalid fixture per failure mode.

## Compatibility strategy

The risk is silent drift: a Python model changes, the schema does not, and the
TypeScript (or Android) consumer breaks.

### Python

Pydantic models live with the code that uses them. A contract test
(`cloud/api/tests/test_contracts.py`) runs each fixture through **both**:

1. the canonical JSON Schema (`jsonschema`), and
2. the Pydantic model,

and asserts they agree on accept/reject for every fixture. If a model gains a
field, tightens a constraint or changes a type without the schema being
updated, the fixtures disagree and CI fails. This is implemented in M1 for
`api/health.schema.json`.

### TypeScript

When the first TypeScript consumer exists (Supabase Edge Functions, M4), types
are **generated** from the canonical schemas with a pinned
`json-schema-to-typescript` dev dependency:

```
npm run contracts:gen    # schema -> supabase/functions/_shared/contracts.ts
npm run contracts:check  # regenerate; fail if the committed output differs
```

The same fixtures are validated with Ajv in a Node test, mirroring the Python
test. No TypeScript contract type is written by hand. This step is documented
now and deliberately not installed until a consumer exists, to avoid dead
tooling.

### Kotlin (later)

`kotlinx.serialization` models validated against the same fixtures in an
Android unit test, or generated types if a stable generator is chosen at M5.

## Change process

1. Edit the canonical schema.
2. Add/update fixtures (a valid case and each invalid case).
3. Update every consumer model and run both language test suites.
4. Versioning: additive optional fields are backward compatible; removing or
   tightening fields requires a new schema file (`v2`) until all consumers
   migrate.

A PR that changes a consumer model without touching the schema (or vice
versa) must be rejected in review, and the fixture-agreement test is the
automated backstop.
