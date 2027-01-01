"""Import contracts from OpenAPI 3.x documents."""

from __future__ import annotations

from typing import Any

from driftguard.model import ALL_TYPES, BOUNDS, Contract, Endpoint, Node

_METHODS = {"get", "put", "post", "delete", "patch", "head", "options"}
_KNOWN_FORMATS = {"uuid", "date-time", "date", "email", "uri"}


class OpenAPIError(ValueError):
    """The document cannot be interpreted as OpenAPI 3.x."""


class _Importer:
    def __init__(self, document: dict[str, Any]) -> None:
        self.document = document

    def resolve(self, ref: str) -> dict[str, Any]:
        if not ref.startswith("#/"):
            raise OpenAPIError(f"only local references are supported, got {ref!r}")
        target: Any = self.document
        for part in ref[2:].split("/"):
            try:
                target = target[part.replace("~1", "/").replace("~0", "~")]
            except (KeyError, TypeError):
                raise OpenAPIError(f"dangling reference {ref!r}") from None
        return target

    def node(self, raw: dict[str, Any], seen: tuple[str, ...] = ()) -> Node:
        if "$ref" in raw:
            ref = raw["$ref"]
            if ref in seen:
                return Node()  # recursive models end in "unknown", which the diff skips
            return self.node(self.resolve(ref), (*seen, ref))

        if "allOf" in raw:
            siblings = {k: v for k, v in raw.items() if k != "allOf"}
            parts = [self.node(p, seen) for p in raw["allOf"]]
            if siblings:
                parts.append(self.node(siblings, seen))
            return _merge_all(parts)
        for keyword in ("anyOf", "oneOf"):
            if keyword in raw:
                return _merge_any([self.node(p, seen) for p in raw[keyword]])

        declared = raw.get("type")
        types = {declared} if isinstance(declared, str) else set(declared or [])
        if not types:
            if "properties" in raw:
                types = {"object"}
            elif "items" in raw:
                types = {"array"}
        if raw.get("nullable"):  # OpenAPI 3.0 spelling
            types.add("null")

        enum = raw.get("enum", [raw["const"]] if "const" in raw else None)
        items = raw.get("items")
        fmt = raw.get("format")
        return Node(
            types=frozenset(types & ALL_TYPES),
            properties={k: self.node(v, seen) for k, v in raw.get("properties", {}).items()},
            required=frozenset(raw.get("required", [])),
            items=self.node(items, seen) if isinstance(items, dict) else None,
            format=fmt if fmt in _KNOWN_FORMATS else None,
            enum=tuple(enum) if enum is not None else None,
            bounds={k: raw[k] for k in BOUNDS if k in raw},
            closed=raw.get("additionalProperties") is False,
        )

    def body(self, holder: dict[str, Any] | None) -> Node | None:
        if holder and "$ref" in holder:
            holder = self.resolve(holder["$ref"])
        content = (holder or {}).get("content", {})
        media = next((v for k, v in content.items() if "json" in k), None)
        return self.node(media["schema"]) if media and "schema" in media else None

    def params(self, raw_params: list[dict[str, Any]]) -> Node | None:
        properties, required = {}, set()
        for raw in raw_params:
            param = self.resolve(raw["$ref"]) if "$ref" in raw else raw
            if param.get("in") not in {"query", "header"}:
                continue  # path parameters are part of the endpoint key
            name = f"{param['in']}:{param['name']}"
            properties[name] = self.node(param.get("schema", {}))
            if param.get("required"):
                required.add(name)
        if not properties:
            return None
        return Node(
            types=frozenset({"object"}), properties=properties, required=frozenset(required)
        )


def _merge_all(parts: list[Node]) -> Node:
    properties: dict[str, Node] = {}
    required: set[str] = set()
    types: set[str] = set()
    bounds: dict[str, float] = {}
    for p in parts:
        properties |= p.properties
        required |= p.required
        types |= p.types
        bounds |= p.bounds
    return Node(
        types=frozenset(types),
        properties=properties,
        required=frozenset(required),
        items=next((p.items for p in parts if p.items), None),
        format=next((p.format for p in parts if p.format), None),
        enum=next((p.enum for p in parts if p.enum is not None), None),
        bounds=bounds,
        closed=any(p.closed for p in parts),
    )


def _merge_any(parts: list[Node]) -> Node:
    """Union of alternatives: a field is only required if every object branch requires it."""
    real = [p for p in parts if p.types - {"null"}]
    if len(real) == 1:
        # Pydantic writes Optional[X] this way; keep X's constraints intact.
        only = real[0]
        return Node(
            types=frozenset().union(*(p.types for p in parts)),
            properties=only.properties,
            required=only.required,
            items=only.items,
            format=only.format,
            enum=only.enum,
            bounds=only.bounds,
            closed=only.closed,
        )
    objects = [p for p in real if "object" in p.types]
    properties: dict[str, Node] = {}
    for p in objects:
        for name, child in p.properties.items():
            known = properties.get(name)
            properties[name] = _merge_any([known, child]) if known else child
    return Node(
        types=frozenset().union(*(p.types for p in parts)),
        properties=properties,
        required=frozenset.intersection(*(p.required for p in objects)) if objects else frozenset(),
        items=next((p.items for p in real if p.items), None),
    )


def from_openapi(document: dict[str, Any], service: str | None = None, label: str = "") -> Contract:
    if not str(document.get("openapi", "")).startswith("3."):
        raise OpenAPIError("expected an OpenAPI 3.x document")
    importer = _Importer(document)
    info = document.get("info", {})
    endpoints: dict[str, Endpoint] = {}
    for path, item in document.get("paths", {}).items():
        shared = item.get("parameters", [])
        for method, op in item.items():
            if method not in _METHODS:
                continue
            endpoint = Endpoint(
                method=method.upper(),
                path=path,
                params=importer.params([*shared, *op.get("parameters", [])]),
                request=importer.body(op.get("requestBody")),
                responses={
                    str(status): importer.body(response) or Node()
                    for status, response in op.get("responses", {}).items()
                },
            )
            endpoints[endpoint.key] = endpoint
    return Contract(
        service=service or info.get("title", "service"),
        endpoints=endpoints,
        label=label or info.get("version", ""),
        source="openapi",
    )
