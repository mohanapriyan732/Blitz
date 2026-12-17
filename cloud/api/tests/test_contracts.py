"""Contract drift tests.

For every fixture, the canonical JSON Schema and the Pydantic model must agree
on accept/reject - and the fixture directory (valid/ or invalid/) states the
expected verdict. A model change without a schema change fails here.
"""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import BaseModel, ValidationError

from app.contracts import ErrorResponse, HealthResponse, MeResponse

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACT_DIR = REPO_ROOT / "shared" / "contracts" / "api"

CASES = [
    ("health", HealthResponse),
    ("me", MeResponse),
    ("error", ErrorResponse),
]


@pytest.mark.parametrize(("name", "model"), CASES)
def test_fixtures_agree_with_canonical_schema(name: str, model: type[BaseModel]) -> None:
    schema = json.loads((CONTRACT_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    fixtures = sorted((CONTRACT_DIR / "fixtures" / name).rglob("*.json"))
    assert fixtures, f"no fixtures found for {name}"

    for path in fixtures:
        data = json.loads(path.read_text(encoding="utf-8"))
        expected = "valid" in path.parts
        schema_ok = validator.is_valid(data)
        try:
            model.model_validate(data)
            model_ok = True
        except ValidationError:
            model_ok = False

        assert schema_ok is expected, f"{path}: schema verdict {schema_ok}, expected {expected}"
        assert model_ok is expected, f"{path}: model verdict {model_ok}, expected {expected}"
