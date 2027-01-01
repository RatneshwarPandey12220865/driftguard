"""The compatibility engine.

Compatibility is a subset question whose direction flips with who sends the payload:

* **response** - everything the *new* server can send must be readable by an old client,
  so ``new`` must be a subset of ``old``;
* **request** - everything an *old* client can send must be accepted by the new server,
  so ``old`` must be a subset of ``new``.

That is why "optional became required" is harmless in a response and breaking in a
request. ``tests/unit/test_diff_properties.py`` checks the subset claim on generated data.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any

from driftguard.model import BOUNDS, Contract, Direction, Endpoint, Node
from driftguard.renames import match_renames
from driftguard.rules import BY_NAME, Rule, Severity


@dataclass(frozen=True)
class Change:
    rule: Rule
    endpoint: str
    location: str
    path: str
    message: str
    before: str = ""
    after: str = ""
    severity: Severity = Severity.SAFE
    confidence: float | None = None
    consumers: tuple[str, ...] = ()
    waived: str = ""

    @property
    def effective(self) -> bool:
        """Whether this change still counts towards the gate."""
        return not self.waived

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule.id,
            "name": self.rule.name,
            "severity": self.severity.label,
            "endpoint": self.endpoint,
            "location": self.location,
            "path": self.path,
            "message": self.message,
            "before": self.before,
            "after": self.after,
            "why": self.rule.why,
            "confidence": self.confidence,
            "consumers": list(self.consumers),
            "waived": self.waived,
        }


def diff_contracts(old: Contract, new: Contract) -> list[Change]:
    changes: list[Change] = []
    for key in sorted(old.endpoints.keys() | new.endpoints.keys()):
        before, after = old.endpoints.get(key), new.endpoints.get(key)
        if after is None:
            changes.append(_change("endpoint-removed", key, "operation", "", f"{key} was removed"))
        elif before is None:
            changes.append(_change("endpoint-added", key, "operation", "", f"{key} was added"))
        else:
            changes += diff_endpoint(before, after)
    return sorted(changes, key=lambda c: (-c.severity, c.endpoint, c.location, c.path, c.rule.id))


def diff_endpoint(old: Endpoint, new: Endpoint) -> list[Change]:
    key = old.key
    out: list[Change] = []
    empty = Node(types=frozenset({"object"}))

    for location in ("params", "request"):
        a, b = getattr(old, location), getattr(new, location)
        if a or b:
            walker = _Walker(key, location, Direction.REQUEST)
            out += walker.compare(a or empty, b or empty, "$")

    for status in sorted(old.responses.keys() | new.responses.keys()):
        location = f"response {status}"
        if status not in new.responses:
            name = "success-status-removed" if status.startswith("2") else "error-status-removed"
            out.append(
                _change(name, key, location, "", f"{key} no longer returns {status}", before=status)
            )
        elif status not in old.responses:
            out.append(
                _change(
                    "status-added",
                    key,
                    location,
                    "",
                    f"{key} can now return {status}",
                    after=status,
                )
            )
        else:
            walker = _Walker(key, location, Direction.RESPONSE)
            out += walker.compare(old.responses[status], new.responses[status], "$")
    return out


def diff_nodes(old: Node, new: Node, direction: Direction) -> list[Change]:
    """Compare two bare schemas. Used by tests and by ``driftguard diff`` on raw payloads."""
    return list(_Walker("payload", direction.value, direction).compare(old, new, "$"))


def _change(name: str, endpoint: str, location: str, path: str, message: str, **kw: Any) -> Change:
    rule = BY_NAME[name]
    return Change(rule, endpoint, location, path, message, severity=rule.severity, **kw)


def _covers(wide: frozenset[str], narrow: frozenset[str]) -> bool:
    """True if every type in ``narrow`` is accepted by ``wide`` (integer is a number)."""
    return all(t in wide or (t == "integer" and "number" in wide) for t in narrow)


def _comparable(old: Node, new: Node) -> bool:
    """Whether value constraints on the two sides talk about the same kind of value."""
    a, b = old.concrete_types, new.concrete_types
    numeric = {"integer", "number"}
    return bool(a & b) or bool(a & numeric and b & numeric)


class _Walker:
    def __init__(self, endpoint: str, location: str, direction: Direction) -> None:
        self.endpoint = endpoint
        self.location = location
        self.response = direction is Direction.RESPONSE

    def _emit(self, name: str, path: str, message: str, **kw: Any) -> Change:
        prefix = "response" if self.response else "request"
        return _change(f"{prefix}-{name}", self.endpoint, self.location, path, message, **kw)

    def compare(self, old: Node, new: Node, path: str) -> Iterator[Change]:
        if old.unknown or new.unknown:
            return  # an empty list or an unprobed branch is missing evidence, not drift
        yield from self._types(old, new, path)
        if "object" in old.types and "object" in new.types:
            yield from self._fields(old, new, path)
        if old.items and new.items:
            yield from self.compare(old.items, new.items, f"{path}[]")
        if _comparable(old, new):
            yield from self._enum(old, new, path)
            yield from self._format(old, new, path)
            yield from self._bounds(old, new, path)

    # -- types -----------------------------------------------------------------------

    def _types(self, old: Node, new: Node, path: str) -> Iterator[Change]:
        if old.types == new.types:
            return
        shown = {"before": old.describe(), "after": new.describe()}
        text = f"{old.describe()} -> {new.describe()}"

        if self.response:
            if old.types == {"null"}:
                # We only ever saw null, so a real type is new knowledge rather than drift.
                yield self._emit("type-narrowed", path, f"type is now known: {text}", **shown)
                return
            if new.nullable and not old.nullable:
                yield self._emit("now-nullable", path, f"can now be null: {text}", **shown)
            a, b = old.concrete_types, new.concrete_types
            if a == b:
                if old.nullable and not new.nullable:
                    yield self._emit("type-narrowed", path, f"no longer null: {text}", **shown)
            elif not b:
                return  # only null observed this time; nullability is reported above
            elif _covers(a, b):
                yield self._emit("type-narrowed", path, text, **shown)
            elif _covers(b, a):
                yield self._emit("type-widened", path, text, **shown)
            else:
                yield self._emit("type-changed", path, text, **shown)
        elif _covers(new.types, old.types):
            yield self._emit("type-widened", path, text, **shown)
        else:
            yield self._emit("type-narrowed", path, text, **shown)

    # -- object fields ---------------------------------------------------------------

    def _fields(self, old: Node, new: Node, path: str) -> Iterator[Change]:
        removed = {k: v for k, v in old.properties.items() if k not in new.properties}
        added = {k: v for k, v in new.properties.items() if k not in old.properties}

        for r in match_renames(removed, added):
            was, now = removed.pop(r.old), added.pop(r.new)
            yield self._emit(
                "field-renamed",
                f"{path}.{r.old}",
                f"'{r.old}' looks renamed to '{r.new}'",
                before=f"{r.old}: {was.describe()}",
                after=f"{r.new}: {now.describe()}",
                confidence=r.confidence,
            )

        for name, node in removed.items():
            change = self._emit(
                "field-removed", f"{path}.{name}", f"'{name}' was removed", before=node.describe()
            )
            if not self.response and new.closed:
                change = replace(change, severity=Severity.BREAKING)  # extra fields are rejected
            yield change

        for name, node in added.items():
            mandatory = name in new.required
            if self.response:
                rule = "field-added"
            else:
                rule = "required-field-added" if mandatory else "optional-field-added"
            kind = "required" if mandatory else "optional"
            yield self._emit(
                rule, f"{path}.{name}", f"{kind} field '{name}' was added", after=node.describe()
            )

        for name in old.properties.keys() & new.properties.keys():
            was, now = name in old.required, name in new.required
            if was != now:
                rule = "field-now-required" if now else "field-now-optional"
                yield self._emit(
                    rule,
                    f"{path}.{name}",
                    f"'{name}' is now {'required' if now else 'optional'}",
                    before="required" if was else "optional",
                    after="required" if now else "optional",
                )
            yield from self.compare(old.properties[name], new.properties[name], f"{path}.{name}")

        if not self.response and new.closed and not old.closed:
            yield self._emit("unknown-fields-rejected", path, "unknown fields are now rejected")

    # -- value constraints -----------------------------------------------------------

    def _enum(self, old: Node, new: Node, path: str) -> Iterator[Change]:
        if old.enum == new.enum:
            return
        if old.enum is None or new.enum is None:
            # A free value became a closed list, or the other way round.
            tightened = old.enum is None
            yield self._emit(
                "constraint-tightened" if tightened else "constraint-loosened",
                path,
                "values are now restricted to a list" if tightened else "any value is now allowed",
                before="any value" if old.enum is None else ", ".join(map(str, old.enum)),
                after="any value" if new.enum is None else ", ".join(map(str, new.enum)),
            )
            return
        for value in [v for v in new.enum if v not in old.enum]:
            yield self._emit("enum-value-added", path, f"new value {value!r}", after=str(value))
        for value in [v for v in old.enum if v not in new.enum]:
            yield self._emit("enum-value-removed", path, f"lost value {value!r}", before=str(value))

    def _format(self, old: Node, new: Node, path: str) -> Iterator[Change]:
        if old.format != new.format:
            before, after = old.format or "plain", new.format or "plain"
            yield self._emit(
                "format-changed", path, f"format {before} -> {after}", before=before, after=after
            )

    def _bounds(self, old: Node, new: Node, path: str) -> Iterator[Change]:
        for keyword, stricter in BOUNDS.items():
            a, b = old.bounds.get(keyword), new.bounds.get(keyword)
            if a == b:
                continue
            if a is None:
                tightened = True
            elif b is None:
                tightened = False
            else:
                tightened = (b - a) * stricter > 0
            yield self._emit(
                "constraint-tightened" if tightened else "constraint-loosened",
                path,
                f"{keyword} {'none' if a is None else a} -> {'none' if b is None else b}",
                before="none" if a is None else str(a),
                after="none" if b is None else str(b),
            )
