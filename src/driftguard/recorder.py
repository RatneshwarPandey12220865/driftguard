"""Records a contract by calling a running service.

Only the standard library is used, so the recorder runs in a bare CI image.
"""

from __future__ import annotations

import itertools
import json
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from driftguard.config import Config, Probe
from driftguard.infer import infer
from driftguard.model import Contract, Endpoint, Node


class RecordError(RuntimeError):
    """The service could not be probed."""


@dataclass(frozen=True)
class Sample:
    status: int
    payload: Any
    is_json: bool = True


Transport = Callable[[str, str, dict[str, str], Any], Sample]


def http_transport(timeout: float) -> Transport:
    def send(method: str, url: str, headers: dict[str, str], body: Any) -> Sample:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        for name, value in headers.items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as exc:  # 4xx and 5xx are part of the contract
            status, raw = exc.code, exc.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            reason = getattr(exc, "reason", exc)
            raise RecordError(f"{method} {url} failed: {reason}") from None
        try:
            return Sample(status, json.loads(raw))
        except ValueError:
            return Sample(status, None, is_json=False)

    return send


def requests_for(probe: Probe, base_url: str) -> Iterator[tuple[str, Any]]:
    names = list(probe.args)
    for values in itertools.product(*probe.args.values()):
        path = probe.path
        for name, value in zip(names, values, strict=True):
            path = path.replace(f"{{{name}}}", urllib.parse.quote(str(value), safe=""))
        query = f"?{urllib.parse.urlencode(probe.query)}" if probe.query else ""
        for body in probe.bodies or (None,):
            yield f"{base_url}{path}{query}", body


def record(config: Config, label: str = "", transport: Transport | None = None) -> Contract:
    if not config.probes:
        raise RecordError("nothing to record: the config has no [[probe]] entries")
    send = transport or http_transport(config.timeout)
    responses: dict[str, dict[str, list[Any]]] = defaultdict(lambda: defaultdict(list))
    opaque: set[tuple[str, str]] = set()
    bodies: dict[str, list[Any]] = defaultdict(list)
    endpoints: dict[str, Probe] = {}

    for probe in config.probes:
        endpoints.setdefault(probe.key, probe)
        for url, body in requests_for(probe, config.base_url):
            sample = send(probe.method, url, probe.headers, body)
            if sample.status >= 500:
                raise RecordError(
                    f"{probe.method} {url} returned {sample.status}; refusing to record a "
                    "contract from a failing service"
                )
            status = str(sample.status)
            if sample.is_json:
                responses[probe.key][status].append(sample.payload)
            else:
                opaque.add((probe.key, status))
            if body is not None and sample.status < 400:
                bodies[probe.key].append(body)

    built = {}
    for key, probe in endpoints.items():
        nodes: dict[str, Node] = {s: infer(p) for s, p in responses[key].items()}
        for known, status in opaque:
            if known == key:
                nodes.setdefault(status, Node())
        built[key] = Endpoint(
            method=probe.method,
            path=probe.path,
            request=infer(bodies[key]) if bodies[key] else None,
            responses=nodes,
        )
    return Contract(service=config.service, endpoints=built, label=label)
