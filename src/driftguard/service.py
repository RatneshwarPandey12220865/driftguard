"""Use cases shared by the CLI and the HTTP server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from driftguard.diff import diff_contracts
from driftguard.infer import infer
from driftguard.model import Contract, Endpoint
from driftguard.openapi import from_openapi
from driftguard.policy import Policy, Report
from driftguard.store import now


def compare(
    old: Contract, new: Contract, policy: Policy, old_name: str = "", new_name: str = ""
) -> Report:
    return Report(
        old=old,
        new=new,
        changes=policy.apply(diff_contracts(old, new)),
        policy=policy,
        old_name=old_name or old.label or "baseline",
        new_name=new_name or new.label or "candidate",
        created_at=now(),
    )


def parse_document(raw: Any, name: str = "payload") -> Contract:
    """Accept a DriftGuard export, an OpenAPI document or a bare example payload."""
    if isinstance(raw, dict) and "driftguard" in raw:
        return Contract.from_dict(raw)
    if isinstance(raw, dict) and "openapi" in raw:
        return from_openapi(raw)
    endpoint = Endpoint("GET", "/payload", responses={"200": infer([raw])})
    return Contract(service=name, endpoints={endpoint.key: endpoint}, source="sample")


def load_document(path: str | Path) -> Contract:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"{path} does not exist") from None
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from None
    return parse_document(raw, path.stem)
