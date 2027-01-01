"""The rule catalogue.

Each change the engine can report has a stable ID, so teams can waive or re-grade one
rule without touching code. ``why`` is written for the person whose build just failed.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class Severity(IntEnum):
    SAFE = 0
    RISKY = 1
    BREAKING = 2

    @property
    def label(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, text: str) -> Severity:
        try:
            return cls[text.upper()]
        except KeyError:
            raise ValueError(f"unknown severity {text!r}; use safe, risky or breaking") from None


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    severity: Severity
    why: str


_B, _R, _S = Severity.BREAKING, Severity.RISKY, Severity.SAFE

_CATALOGUE = [
    # Operations
    Rule("OP001", "endpoint-removed", _B, "Existing calls will start returning 404 or 405."),
    Rule("OP002", "endpoint-added", _S, "Nobody depends on an endpoint that did not exist."),
    Rule("OP003", "success-status-removed", _B,
         "Clients that branch on this status code will treat success as failure."),
    Rule("OP004", "status-added", _R, "Clients may not have a branch for this status code."),
    Rule("OP005", "error-status-removed", _S, "The error can no longer occur."),
    # Responses: the new payload must still satisfy a client written for the old one
    Rule("RS101", "response-field-removed", _B, "Clients reading this field now get undefined."),
    Rule("RS102", "response-field-added", _S, "Tolerant readers ignore fields they don't know."),
    Rule("RS103", "response-field-renamed", _B,
         "The data still exists, but under a name no current client looks for."),
    Rule("RS104", "response-field-now-optional", _B,
         "Clients that never checked for absence will fail when it is missing."),
    Rule("RS105", "response-field-now-required", _S, "The response promises more than before."),
    Rule("RS106", "response-type-changed", _B, "Typed clients will fail to deserialise this."),
    Rule("RS107", "response-type-widened", _B, "Clients can now receive a type they never handled."),
    Rule("RS108", "response-now-nullable", _B, "A null here is a classic NullPointerException."),
    Rule("RS109", "response-type-narrowed", _S, "Every value sent was already possible before."),
    Rule("RS110", "response-enum-value-added", _R, "Exhaustive switches will miss the new value."),
    Rule("RS111", "response-enum-value-removed", _S, "Clients keep an unused branch, nothing else."),
    Rule("RS112", "response-format-changed", _R, "Parsing code written for the old format may fail."),
    Rule("RS113", "response-constraint-loosened", _R,
         "Values can exceed limits that clients sized buffers or columns for."),
    Rule("RS114", "response-constraint-tightened", _S, "Every value was already allowed before."),
    # Requests: a payload from an old client must still be accepted
    Rule("RQ201", "request-required-field-added", _B, "Existing callers don't send it, so they get 422."),
    Rule("RQ202", "request-optional-field-added", _S, "Existing callers can ignore it."),
    Rule("RQ203", "request-field-removed", _R, "Callers still send it; it is now silently ignored."),
    Rule("RQ204", "request-field-renamed", _B, "Callers still send the old name."),
    Rule("RQ205", "request-field-now-required", _B, "Callers that omitted it will be rejected."),
    Rule("RQ206", "request-field-now-optional", _S, "Callers that send it are still accepted."),
    Rule("RQ207", "request-type-narrowed", _B, "Values that used to be accepted are now rejected."),
    Rule("RQ208", "request-type-widened", _S, "Everything accepted before is still accepted."),
    Rule("RQ209", "request-enum-value-removed", _B, "Callers sending this value will be rejected."),
    Rule("RQ210", "request-enum-value-added", _S, "Callers can ignore the new value."),
    Rule("RQ211", "request-constraint-tightened", _B, "Some previously valid values are now rejected."),
    Rule("RQ212", "request-constraint-loosened", _S, "Everything accepted before is still accepted."),
    Rule("RQ213", "request-format-changed", _R, "Values in the old format may be rejected."),
    Rule("RQ214", "request-unknown-fields-rejected", _B, "Callers sending extra fields will now fail."),
]  # fmt: skip

RULES: dict[str, Rule] = {r.id: r for r in _CATALOGUE}
BY_NAME: dict[str, Rule] = {r.name: r for r in _CATALOGUE}


def find_rule(ref: str) -> Rule:
    rule = RULES.get(ref.upper()) or BY_NAME.get(ref.lower())
    if rule is None:
        raise ValueError(f"unknown rule {ref!r}")
    return rule
