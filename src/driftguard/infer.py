"""Infer a contract from example payloads.

One sample proves very little: a field missing from it may be optional, a ``null`` may
hide a string. Inference therefore merges *many* samples, and a field is only
``required`` if every object observed at that position carried it.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from typing import Any

from driftguard.model import Node

MAX_EVIDENCE = 24

_FORMATS: list[tuple[str, re.Pattern[str]]] = [
    ("uuid", re.compile(r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$", re.I)),
    (
        "date-time",
        re.compile(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?$"),
    ),
    ("date", re.compile(r"^\d{4}-\d\d-\d\d$")),
    ("email", re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")),
    ("uri", re.compile(r"^https?://\S+$")),
]


def detect_format(value: str) -> str | None:
    return next((name for name, pattern in _FORMATS if pattern.match(value)), None)


def json_type(value: Any) -> str:
    # bool is a subclass of int, so it has to be tested first.
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list | tuple):
        return "array"
    raise TypeError(f"not a JSON value: {type(value).__name__}")


def _digest(value: Any) -> str:
    return hashlib.sha256(repr(value).encode()).hexdigest()[:10]


def infer(samples: Iterable[Any]) -> Node:
    """Build the narrowest Node that accepts every sample."""
    samples = list(samples)
    if not samples:
        return Node()

    types = {json_type(s) for s in samples}
    if "number" in types:
        types.discard("integer")  # integers are valid numbers; the wider type wins

    objects = [s for s in samples if isinstance(s, dict)]
    properties: dict[str, Node] = {}
    required: set[str] = set()
    if objects:
        names = {name: None for obj in objects for name in obj}  # ordered set
        for name in names:
            present = [obj[name] for obj in objects if name in obj]
            properties[name] = infer(present)
            if len(present) == len(objects):
                required.add(name)

    elements = [el for s in samples if isinstance(s, list | tuple) for el in s]

    strings = [s for s in samples if isinstance(s, str)]
    formats = {detect_format(s) for s in strings}
    fmt = formats.pop() if len(formats) == 1 else None

    # Booleans and nulls collide constantly, so they say nothing about identity.
    scalars = [s for s in samples if isinstance(s, str | int | float) and not isinstance(s, bool)]
    evidence = frozenset(_digest(s) for s in scalars[:MAX_EVIDENCE])

    return Node(
        types=frozenset(types),
        properties=properties,
        required=frozenset(required),
        items=infer(elements) if elements else None,
        format=fmt,
        evidence=evidence,
    )
