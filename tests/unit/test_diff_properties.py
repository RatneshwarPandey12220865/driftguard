"""Checks the engine's central claim against an independent oracle.

The engine says "safe" by comparing schemas. The validator knows nothing about diffs; it
only answers "does this payload fit this schema?". If the engine calls a change safe, no
payload may exist that proves it wrong. Thousands of generated payloads try to.
"""

import random

import pytest

from driftguard.diff import diff_nodes
from driftguard.model import Direction, Node
from driftguard.rules import Severity
from driftguard.validate import validate
from tests.schemas import mutate, random_node, random_value

SEEDS = range(400)
PAYLOADS = 25


def evolve(seed: int) -> tuple[random.Random, Node, Node]:
    rng = random.Random(seed)
    old = new = random_node(rng)
    for _ in range(rng.randint(1, 3)):
        new = mutate(rng, new)
    return rng, old, new


@pytest.mark.parametrize("direction", list(Direction))
def test_a_schema_never_drifts_from_itself(direction):
    for seed in SEEDS:
        node = random_node(random.Random(seed))
        assert diff_nodes(node, node, direction) == [], f"seed {seed}"


@pytest.mark.parametrize("direction", list(Direction))
def test_safe_verdicts_survive_generated_payloads(direction):
    judged_safe = 0
    for seed in SEEDS:
        rng, old, new = evolve(seed)
        changes = diff_nodes(old, new, direction)
        if any(c.severity is not Severity.SAFE for c in changes):
            continue
        judged_safe += 1
        # The producer writes with its schema, the other side reads with its own.
        producer, reader = (new, old) if direction is Direction.RESPONSE else (old, new)
        for _ in range(PAYLOADS):
            payload = random_value(rng, producer)
            problems = validate(reader, payload)
            assert not problems, f"seed {seed}: called safe, but {problems[0]} for {payload}"
    assert judged_safe >= 50, "the generator stopped producing safe changes; the test is vacuous"


@pytest.mark.parametrize("direction", list(Direction))
def test_every_incompatibility_found_by_payloads_is_reported(direction):
    """The reverse check: a payload that breaks the reader must have a matching finding."""
    witnessed = 0
    for seed in SEEDS:
        rng, old, new = evolve(seed)
        producer, reader = (new, old) if direction is Direction.RESPONSE else (old, new)
        payloads = (random_value(rng, producer) for _ in range(PAYLOADS))
        if any(validate(reader, p) for p in payloads):
            witnessed += 1
            worst = max((c.severity for c in diff_nodes(old, new, direction)), default=None)
            assert worst is not None, f"seed {seed}: drift was missed"
            assert worst > Severity.SAFE, f"seed {seed}: drift was called safe"
    assert witnessed >= 50, "the generator stopped producing incompatible changes"


def test_generated_payloads_conform_to_their_own_schema():
    """Guards the oracle itself: a broken generator would make the tests above meaningless."""
    for seed in SEEDS:
        rng = random.Random(seed)
        node = random_node(rng)
        assert validate(node, random_value(rng, node)) == [], f"seed {seed}"
