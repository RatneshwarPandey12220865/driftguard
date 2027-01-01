"""A small validator for :class:`Node`.

It has two jobs: ``driftguard verify`` checks one live payload against the registered
contract, and the property tests use it as an independent oracle for the diff engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from driftguard.infer import detect_format, json_type
from driftguard.model import Node


@dataclass(frozen=True)
class Violation:
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


def _accepts_type(node: Node, actual: str) -> bool:
    return actual in node.types or (actual == "integer" and "number" in node.types)


def validate(node: Node, value: Any, path: str = "$") -> list[Violation]:
    if node.unknown:
        return []
    actual = json_type(value)
    if not _accepts_type(node, actual):
        return [Violation(path, f"expected {node.describe()}, got {actual}")]
    if actual == "null":
        return []

    out: list[Violation] = []
    if node.enum is not None and value not in node.enum:
        out.append(Violation(path, f"{value!r} is not one of {list(node.enum)}"))

    if actual == "object":
        for name in sorted(node.required - value.keys()):
            out.append(Violation(f"{path}.{name}", "required field is missing"))
        for name, child in node.properties.items():
            if name in value:
                out += validate(child, value[name], f"{path}.{name}")
        if node.closed:
            for name in sorted(value.keys() - node.properties.keys()):
                out.append(Violation(f"{path}.{name}", "unexpected field"))
    elif actual == "array":
        out += _check_bounds(node, len(value), "minItems", "maxItems", path)
        if node.items:
            for i, element in enumerate(value):
                out += validate(node.items, element, f"{path}[{i}]")
    elif actual == "string":
        out += _check_bounds(node, len(value), "minLength", "maxLength", path)
        if node.format and detect_format(value) != node.format:
            out.append(Violation(path, f"not a valid {node.format}"))
    elif actual in {"integer", "number"}:
        out += _check_bounds(node, value, "minimum", "maximum", path)
    return out


def _check_bounds(node: Node, size: float, low: str, high: str, path: str) -> list[Violation]:
    out = []
    if low in node.bounds and size < node.bounds[low]:
        out.append(Violation(path, f"{size} is below {low} {node.bounds[low]}"))
    if high in node.bounds and size > node.bounds[high]:
        out.append(Violation(path, f"{size} is above {high} {node.bounds[high]}"))
    return out
