"""Loads ``driftguard.toml``. Mistakes are reported with the setting that caused them."""

from __future__ import annotations

import datetime as dt
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from driftguard.policy import Consumer, Gate, Policy, Waiver, parse_overrides
from driftguard.rules import find_rule


class ConfigError(ValueError):
    """The configuration file is missing, malformed or inconsistent."""


@dataclass(frozen=True)
class Probe:
    """One request template. Every combination of list-valued ``args`` becomes a sample."""

    method: str
    path: str
    args: dict[str, list[Any]] = field(default_factory=dict)
    query: dict[str, Any] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    bodies: tuple[Any, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"


@dataclass(frozen=True)
class Config:
    service: str
    base_url: str
    database: Path
    reports: Path
    timeout: float
    probes: tuple[Probe, ...]
    policy: Policy


_ENV = re.compile(r"\$\{([A-Z0-9_]+)\}")


def _expand(text: str) -> str:
    def lookup(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in os.environ:
            raise ConfigError(f"environment variable {name} is referenced but not set")
        return os.environ[name]

    return _ENV.sub(lookup, text)


def _probe(raw: dict[str, Any], defaults: dict[str, str]) -> Probe:
    if "path" not in raw:
        raise ConfigError("every [[probe]] needs a path")
    args = {k: v if isinstance(v, list) else [v] for k, v in raw.get("args", {}).items()}
    wanted = set(re.findall(r"\{(\w+)\}", raw["path"]))
    if missing := wanted - args.keys():
        raise ConfigError(f"probe {raw['path']}: no value for {', '.join(sorted(missing))}")
    return Probe(
        method=raw.get("method", "GET").upper(),
        path=raw["path"],
        args=args,
        query=raw.get("query", {}),
        headers={k: _expand(v) for k, v in (defaults | raw.get("headers", {})).items()},
        bodies=tuple(raw.get("bodies", [])),
    )


def _waiver(raw: dict[str, Any]) -> Waiver:
    if missing := {"rule", "reason", "expires"} - raw.keys():
        raise ConfigError(f"[[waiver]] is missing {', '.join(sorted(missing))}")
    if not isinstance(raw["expires"], dt.date):
        raise ConfigError("[[waiver]] expires must be a TOML date such as 2027-03-31")
    return Waiver(
        rule=find_rule(raw["rule"]).id,
        reason=raw["reason"],
        expires=raw["expires"],
        endpoint=raw.get("endpoint", "*"),
        path=raw.get("path", "*"),
    )


def load_config(path: str | Path) -> Config:
    path = Path(path)
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} does not exist") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from None

    service = raw.get("service", {})
    if missing := {"name", "base_url"} - service.keys():
        raise ConfigError(f"[service] is missing {', '.join(sorted(missing))}")
    root = path.resolve().parent
    try:
        policy = Policy(
            gate=Gate(service.get("fail_on", "breaking")),
            overrides=parse_overrides(raw.get("severity", {})),
            consumers=tuple(
                Consumer(
                    name=c["name"],
                    owner=c.get("owner", ""),
                    uses={k: tuple(v) for k, v in c.get("uses", {}).items()},
                )
                for c in raw.get("consumer", [])
            ),
            waivers=tuple(_waiver(w) for w in raw.get("waiver", [])),
        )
    except ConfigError:
        raise
    except (KeyError, ValueError) as exc:
        raise ConfigError(f"{path.name}: {exc}") from None

    return Config(
        service=service["name"],
        base_url=_expand(service["base_url"]).rstrip("/"),
        database=root / service.get("database", ".driftguard/contracts.db"),
        reports=root / service.get("reports", ".driftguard/reports"),
        timeout=float(service.get("timeout", 10)),
        probes=tuple(_probe(p, service.get("headers", {})) for p in raw.get("probe", [])),
        policy=policy,
    )
