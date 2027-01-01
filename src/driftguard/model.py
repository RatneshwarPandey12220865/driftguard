"""The contract model every other module speaks.

A :class:`Node` is a normalised subset of JSON Schema. Contracts inferred from live
traffic and contracts imported from an OpenAPI document both end up as Nodes, so the
diff engine never needs to know where a contract came from.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

SCALARS = frozenset({"string", "integer", "number", "boolean", "null"})
ALL_TYPES = SCALARS | {"object", "array"}

#: Keywords that narrow the set of accepted values, mapped to the direction that narrows.
#: ``+1`` means a larger number is stricter (minimum), ``-1`` a smaller one (maximum).
BOUNDS: dict[str, int] = {
    "minimum": +1,
    "maximum": -1,
    "minLength": +1,
    "maxLength": -1,
    "minItems": +1,
    "maxItems": -1,
}


class Direction(StrEnum):
    """Who produces the payload. Compatibility rules are mirrored between the two."""

    REQUEST = "request"
    RESPONSE = "response"


@dataclass(frozen=True)
class Node:
    """One position in a payload. An empty ``types`` set means "no evidence", not "anything"."""

    types: frozenset[str] = frozenset()
    properties: dict[str, Node] = field(default_factory=dict)
    required: frozenset[str] = frozenset()
    items: Node | None = None
    format: str | None = None
    enum: tuple[Any, ...] | None = None
    bounds: dict[str, float] = field(default_factory=dict)
    closed: bool = False
    #: Short digests of observed scalar values. They power rename detection without
    #: writing customer data into the registry.
    evidence: frozenset[str] = frozenset()

    @property
    def unknown(self) -> bool:
        return not self.types

    @property
    def nullable(self) -> bool:
        return "null" in self.types

    @property
    def concrete_types(self) -> frozenset[str]:
        return self.types - {"null"}

    def describe(self) -> str:
        """Compact human label such as ``string(email) | null``."""
        if self.unknown:
            return "unknown"
        parts = []
        for name in sorted(self.concrete_types):
            if name == "array" and self.items and not self.items.unknown:
                parts.append(f"array<{self.items.describe()}>")
            elif name == "string" and self.format:
                parts.append(f"string({self.format})")
            else:
                parts.append(name)
        if self.nullable:
            parts.append("null")
        return " | ".join(parts)

    def walk(self, path: str = "$") -> Iterator[tuple[str, Node]]:
        yield path, self
        for name, child in self.properties.items():
            yield from child.walk(f"{path}.{name}")
        if self.items:
            yield from self.items.walk(f"{path}[]")

    def without_evidence(self) -> Node:
        return replace(
            self,
            evidence=frozenset(),
            properties={k: v.without_evidence() for k, v in self.properties.items()},
            items=self.items.without_evidence() if self.items else None,
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": sorted(self.types)}
        if self.properties:
            out["properties"] = {k: v.to_dict() for k, v in sorted(self.properties.items())}
        if self.required:
            out["required"] = sorted(self.required)
        if self.items:
            out["items"] = self.items.to_dict()
        if self.format:
            out["format"] = self.format
        if self.enum is not None:
            out["enum"] = list(self.enum)
        if self.closed:
            out["additionalProperties"] = False
        if self.evidence:
            out["x-evidence"] = sorted(self.evidence)
        out.update(self.bounds)
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Node:
        types = raw.get("type", [])
        types = [types] if isinstance(types, str) else types
        items = raw.get("items")
        enum = raw.get("enum")
        return cls(
            types=frozenset(types),
            properties={k: cls.from_dict(v) for k, v in raw.get("properties", {}).items()},
            required=frozenset(raw.get("required", [])),
            items=cls.from_dict(items) if items else None,
            format=raw.get("format"),
            enum=tuple(enum) if enum is not None else None,
            bounds={k: raw[k] for k in BOUNDS if k in raw},
            closed=raw.get("additionalProperties") is False,
            evidence=frozenset(raw.get("x-evidence", [])),
        )


@dataclass(frozen=True)
class Endpoint:
    """Everything one operation promises: its parameters, body and per-status responses."""

    method: str
    path: str
    params: Node | None = None
    request: Node | None = None
    responses: dict[str, Node] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.method.upper()} {self.path}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method.upper(),
            "path": self.path,
            "params": self.params.to_dict() if self.params else None,
            "request": self.request.to_dict() if self.request else None,
            "responses": {k: v.to_dict() for k, v in sorted(self.responses.items())},
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Endpoint:
        return cls(
            method=raw["method"],
            path=raw["path"],
            params=Node.from_dict(raw["params"]) if raw.get("params") else None,
            request=Node.from_dict(raw["request"]) if raw.get("request") else None,
            responses={k: Node.from_dict(v) for k, v in raw.get("responses", {}).items()},
        )


@dataclass(frozen=True)
class Contract:
    """A named snapshot of a whole service."""

    service: str
    endpoints: dict[str, Endpoint]
    label: str = ""
    source: str = "recorded"

    @property
    def fingerprint(self) -> str:
        """Content hash that ignores labels and evidence, so identical shapes deduplicate."""
        shape = {}
        for key, ep in sorted(self.endpoints.items()):
            clean = Endpoint(
                ep.method,
                ep.path,
                ep.params.without_evidence() if ep.params else None,
                ep.request.without_evidence() if ep.request else None,
                {k: v.without_evidence() for k, v in ep.responses.items()},
            )
            shape[key] = clean.to_dict()
        return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()[:16]

    @property
    def field_count(self) -> int:
        return sum(
            sum(1 for _ in node.walk()) - 1
            for ep in self.endpoints.values()
            for node in [ep.params, ep.request, *ep.responses.values()]
            if node
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "driftguard": 1,
            "service": self.service,
            "label": self.label,
            "source": self.source,
            "endpoints": [ep.to_dict() for _, ep in sorted(self.endpoints.items())],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Contract:
        endpoints = [Endpoint.from_dict(e) for e in raw["endpoints"]]
        return cls(
            service=raw["service"],
            endpoints={e.key: e for e in endpoints},
            label=raw.get("label", ""),
            source=raw.get("source", "recorded"),
        )
