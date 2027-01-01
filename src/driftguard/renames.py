"""Tell a rename apart from an unrelated removal plus addition.

"user_id removed, id added" makes a reviewer work it out alone. Pairing the two gives
them the actual fix. Three signals are combined: type, name and observed values.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from driftguard.model import Node

THRESHOLD = 0.60


@dataclass(frozen=True)
class Rename:
    old: str
    new: str
    confidence: float


def tokens(name: str) -> set[str]:
    """Split snake_case, kebab-case and camelCase: ``billingAddress`` -> {billing, address}."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return {t.lower() for t in re.split(r"[\s_\-.]+", spaced) if t}


def name_similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if ta == tb:
        return 1.0  # only the casing convention changed
    contained = len(ta & tb) / min(len(ta), len(tb)) if ta and tb else 0.0
    ratio = SequenceMatcher(None, a.lower(), b.lower()).ratio()
    return max(ratio, 0.8 * contained)


def score(old_name: str, old: Node, new_name: str, new: Node) -> float:
    if old.unknown or new.unknown or not old.concrete_types & new.concrete_types:
        return 0.0
    name = name_similarity(old_name, new_name)
    if "object" in old.types:
        a, b = set(old.properties), set(new.properties)
        content = len(a & b) / len(a | b) if a | b else 0.0
        return 0.4 * name + 0.6 * content
    if old.evidence and new.evidence:
        # The same values under a new key are far stronger evidence than a similar name.
        overlap = len(old.evidence & new.evidence) / min(len(old.evidence), len(new.evidence))
        return 0.4 * name + 0.6 * overlap
    if (old.format or new.format) and old.format != new.format:
        return 0.5 * name
    return name * 0.95


def match_renames(removed: dict[str, Node], added: dict[str, Node]) -> list[Rename]:
    """Greedy best-first matching; every field takes part in at most one rename."""
    candidates = sorted(
        (
            (score(old_name, old, new_name, new), old_name, new_name)
            for old_name, old in removed.items()
            for new_name, new in added.items()
        ),
        key=lambda c: (-c[0], c[1], c[2]),
    )
    used_old: set[str] = set()
    used_new: set[str] = set()
    out = []
    for confidence, old_name, new_name in candidates:
        if confidence < THRESHOLD:
            break
        if old_name in used_old or new_name in used_new:
            continue
        used_old.add(old_name)
        used_new.add(new_name)
        out.append(Rename(old_name, new_name, round(confidence, 2)))
    return out
