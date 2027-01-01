"""Random schemas, mutations and conforming payloads for the property tests.

Everything is driven by a ``random.Random(seed)``, so a failing seed reproduces exactly.
"""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

from driftguard.model import Node

NAMES = ["id", "name", "email", "total", "status", "city", "sku", "count", "note", "active"]
WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]


def random_node(rng: random.Random, depth: int = 3) -> Node:
    kinds = ["string", "integer", "number", "boolean"]
    kind = rng.choice([*kinds, "object", "object", "array"] if depth else kinds)
    types = {kind} | ({"null"} if rng.random() < 0.2 else set())
    if kind == "object":
        names = rng.sample(NAMES, rng.randint(1, 5))
        return Node(
            types=frozenset(types),
            properties={n: random_node(rng, depth - 1) for n in names},
            required=frozenset(n for n in names if rng.random() < 0.7),
        )
    if kind == "array":
        return Node(types=frozenset(types), items=random_node(rng, depth - 1))
    if kind == "string" and rng.random() < 0.3:
        return Node(types=frozenset(types), enum=tuple(rng.sample(WORDS, 3)))
    if kind == "integer" and rng.random() < 0.4:
        low = rng.randint(0, 10)
        return Node(frozenset(types), bounds={"minimum": low, "maximum": low + rng.randint(5, 50)})
    return Node(types=frozenset(types))


def mutate(rng: random.Random, node: Node) -> Node:
    """Apply one random edit somewhere inside ``node``."""
    if node.properties and rng.random() < 0.75:
        name = rng.choice(sorted(node.properties))
        if rng.random() < 0.6:
            return replace(
                node, properties=node.properties | {name: mutate(rng, node.properties[name])}
            )
        edit = rng.choice(["drop", "add", "toggle"])
        if edit == "drop":
            rest = {k: v for k, v in node.properties.items() if k != name}
            return replace(node, properties=rest, required=node.required - {name})
        if edit == "toggle":
            return replace(node, required=node.required ^ {name})
        fresh = f"zz_{rng.randint(0, 999)}"
        required = node.required | ({fresh} if rng.random() < 0.5 else set())
        return replace(
            node, properties=node.properties | {fresh: random_node(rng, 1)}, required=required
        )
    if node.items and rng.random() < 0.7:
        return replace(node, items=mutate(rng, node.items))
    if node.enum and rng.random() < 0.7:
        if rng.random() < 0.5 and len(node.enum) > 1:
            return replace(node, enum=node.enum[1:])
        return replace(node, enum=(*node.enum, "zulu"))
    if node.bounds and rng.random() < 0.7:
        key = rng.choice(sorted(node.bounds))
        return replace(node, bounds=node.bounds | {key: node.bounds[key] + rng.choice([-2, 2])})
    if rng.random() < 0.5:
        return replace(node, types=node.types ^ {"null"})
    if node.types == {"integer"}:
        return replace(node, types=frozenset({"number"}))
    return random_node(rng, 1)


def random_value(rng: random.Random, node: Node) -> Any:
    """A payload that conforms to ``node``. Mirrors a strict producer: no undeclared fields."""
    if node.nullable and rng.random() < 0.3:
        return None
    kind = rng.choice(sorted(node.concrete_types))
    if kind == "object":
        return {
            name: random_value(rng, child)
            for name, child in node.properties.items()
            if name in node.required or rng.random() < 0.5
        }
    if kind == "array":
        return [random_value(rng, node.items) for _ in range(rng.randint(0, 3))]
    if node.enum:
        return rng.choice(node.enum)
    low = int(node.bounds.get("minimum", -100))
    high = int(node.bounds.get("maximum", max(low, 100)))
    match kind:
        case "string":
            return rng.choice(WORDS)
        case "boolean":
            return rng.random() < 0.5
        case "integer":
            return rng.choice([low, high, rng.randint(low, high)])
        case _:
            return rng.choice([low, high, rng.uniform(low, high)])
