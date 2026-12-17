"""Canonical JSON hashing for validated tool arguments.

Rules: sorted keys, compact separators, UTF-8, NaN/Infinity rejected. This is
JCS-compatible for the JSON subset tool arguments use (no exotic float
formatting). Raw arguments are never persisted - only this digest.
"""

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def argument_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
