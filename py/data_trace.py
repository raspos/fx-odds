"""DATA TRACE 1.0. Domain-neutral checks for a publication and its raw download."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


class TraceError(ValueError):
    """Short, publishable error code; never include URLs containing credentials."""


def require(condition, code):
    if not condition:
        raise TraceError(code)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def sha256(raw: bytes):
    return hashlib.sha256(raw).hexdigest()


def validate_schema(name, document):
    schema = json.loads((SCHEMAS / f"{name}.schema.json").read_bytes())
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(document)


def verify_document(document, raw: bytes):
    validate_schema("data-trace", document)
    require(document["raw_sha256"] == sha256(raw), "RAW_HASH")
    ids = set()
    checked = datetime.fromisoformat(document["checked_at"])
    for obs in document["observations"]:
        require(obs["id"] not in ids, "DUPLICATE_INPUT")
        ids.add(obs["id"])
        require(datetime.fromisoformat(obs["fetched_at"]) <= checked, "FUTURE_COLLECTION")
        require(obs["date"] <= document["base_date"], "FUTURE_INPUT")
    record_ids, keys = set(), set()
    for rec in document["records"]:
        require(rec["id"] not in record_ids and rec["key"] not in keys, "DUPLICATE_RESULT")
        keys.add(rec["key"])
        record_ids.add(rec["id"])
        require(ids.issuperset(rec["inputs"]), "MISSING_INPUT")
        if rec["comparison_date"] is not None:
            require(rec["comparison_date"] < document["base_date"], "BAD_PERIOD")
        value = Decimal(str(rec["value"]))
        require(value.is_finite() and value == Decimal(str(rec["recalculated"])), "CALC_MISMATCH")
        require(value == value.quantize(Decimal(1).scaleb(-rec["decimals"])), "PRECISION")
    return document
