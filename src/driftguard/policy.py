"""Turns raw changes into a decision: who is affected, what is waived, does the build fail?"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from driftguard.diff import Change
from driftguard.model import Contract
from driftguard.rules import Rule, Severity, find_rule


class Gate(StrEnum):
    RISKY = "risky"  # fail on anything that is not provably safe
    BREAKING = "breaking"  # default
    IMPACTING = "impacting"  # fail only if a registered consumer uses the broken field
    NEVER = "never"  # report only


@dataclass(frozen=True)
class Consumer:
    """A known client and the fields it really reads or sends."""

    name: str
    owner: str = ""
    uses: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def affected_by(self, change: Change) -> bool:
        if change.endpoint not in self.uses:
            return False
        if change.location == "operation" or not change.path:
            return True  # the operation or a status code changed: every caller notices
        if change.rule.id in {"RQ201", "RQ205", "RQ211", "RQ214"} or change.location == "params":
            return True  # stricter requests reject callers whether or not they knew the field
        target = normalise(change.path)
        return any(_overlaps(target, normalise(used)) for used in self.uses[change.endpoint])


def normalise(path: str) -> tuple[str, ...]:
    """``$.items[].sku`` and ``items.sku`` address the same field."""
    return tuple(p for p in re.split(r"[.\[\]$]+", path) if p)


def _overlaps(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    n = min(len(a), len(b))
    return a[:n] == b[:n]


@dataclass(frozen=True)
class Waiver:
    """A documented, expiring exception. No reason or no expiry date means no waiver."""

    rule: str
    reason: str
    expires: dt.date
    endpoint: str = "*"
    path: str = "*"

    def covers(self, change: Change, today: dt.date) -> bool:
        return (
            today <= self.expires
            and find_rule(self.rule) == change.rule
            and self.endpoint in ("*", change.endpoint)
            and (self.path == "*" or normalise(self.path) == normalise(change.path))
        )


@dataclass(frozen=True)
class Policy:
    gate: Gate = Gate.BREAKING
    overrides: dict[str, Severity] = field(default_factory=dict)
    consumers: tuple[Consumer, ...] = ()
    waivers: tuple[Waiver, ...] = ()

    def apply(self, changes: list[Change], today: dt.date | None = None) -> list[Change]:
        today = today or dt.date.today()
        out = []
        for change in changes:
            severity = self.overrides.get(change.rule.id, change.severity)
            waiver = next((w for w in self.waivers if w.covers(change, today)), None)
            hit = (
                tuple(c.name for c in self.consumers if c.affected_by(change))
                if severity > Severity.SAFE
                else ()
            )
            out.append(
                replace(
                    change,
                    severity=severity,
                    consumers=hit,
                    waived=f"{waiver.reason} (until {waiver.expires})" if waiver else "",
                )
            )
        return sorted(out, key=lambda c: (-c.severity, c.endpoint, c.location, c.path, c.rule.id))

    def fails(self, changes: list[Change]) -> bool:
        live = [c for c in changes if c.effective]
        match self.gate:
            case Gate.NEVER:
                return False
            case Gate.RISKY:
                return any(c.severity >= Severity.RISKY for c in live)
            case Gate.IMPACTING:
                return any(c.severity is Severity.BREAKING and c.consumers for c in live)
            case _:
                return any(c.severity is Severity.BREAKING for c in live)


@dataclass(frozen=True)
class Report:
    """The result of one comparison, ready to be rendered or serialised."""

    old: Contract
    new: Contract
    changes: list[Change]
    policy: Policy
    old_name: str
    new_name: str
    created_at: str

    @property
    def failed(self) -> bool:
        return self.policy.fails(self.changes)

    def count(self, severity: Severity) -> int:
        return sum(1 for c in self.changes if c.severity is severity and c.effective)

    @property
    def waived(self) -> int:
        return sum(1 for c in self.changes if not c.effective)

    @property
    def semver(self) -> str:
        """The version bump an honest changelog would carry. Waivers don't change this."""
        worst = max((c.severity for c in self.changes), default=None)
        if worst is None:
            return "none"
        if worst is Severity.BREAKING:
            return "major"
        additive = any("added" in c.rule.name for c in self.changes)
        return "minor" if worst is Severity.RISKY or additive else "patch"

    def impact(self) -> dict[str, list[Change]]:
        """Per registered consumer: the live breaking changes that reach it."""
        return {
            consumer.name: [
                c
                for c in self.changes
                if c.effective and c.severity is Severity.BREAKING and consumer.name in c.consumers
            ]
            for consumer in self.policy.consumers
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "service": self.new.service,
            "from": self.old_name,
            "to": self.new_name,
            "created_at": self.created_at,
            "gate": self.policy.gate.value,
            "result": "fail" if self.failed else "pass",
            "semver": self.semver,
            "summary": {s.label: self.count(s) for s in reversed(Severity)}
            | {"waived": self.waived},
            "impact": {name: len(hits) for name, hits in self.impact().items()},
            "changes": [c.to_dict() for c in self.changes],
        }


def parse_overrides(raw: dict[str, str]) -> dict[str, Severity]:
    out: dict[str, Severity] = {}
    for ref, severity in raw.items():
        rule: Rule = find_rule(ref)
        out[rule.id] = Severity.parse(severity)
    return out
