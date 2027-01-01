"""Registry API and dashboard: a shared home for contracts from many repositories."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from driftguard import __version__
from driftguard.policy import Policy, Report
from driftguard.reporting.html import BAND, plural, render_html
from driftguard.reporting.theme import chip, page
from driftguard.rules import Severity
from driftguard.service import compare, parse_document
from driftguard.store import NotFound, Registry, StoredContract


def create_app(database: str | Path) -> FastAPI:
    app = FastAPI(title="DriftGuard registry", version=__version__)
    registry = Registry(database)

    @app.exception_handler(NotFound)
    async def not_found(_: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    def report_for(service: str, old: int | None, new: int | None) -> Report:
        after = registry.get(service, new)
        before = registry.get(service, max(1, after.version - 1) if old is None else old)
        return compare(before.contract, after.contract, Policy(), before.name, after.name)

    @app.get("/api/services")
    def services() -> list[str]:
        return registry.services()

    @app.get("/api/services/{service}/versions")
    def versions(service: str) -> list[dict[str, Any]]:
        found = registry.versions(service)
        if not found:
            raise NotFound(f"the registry has no contract for {service!r}")
        return [
            {
                "version": s.version,
                "label": s.contract.label,
                "fingerprint": s.contract.fingerprint,
                "endpoints": len(s.contract.endpoints),
                "created_at": s.created_at,
            }
            for s in found
        ]

    @app.post("/api/services/{service}/versions", status_code=201)
    def publish(service: str, document: dict[str, Any], label: str = "") -> JSONResponse:
        """Publish a DriftGuard export or an OpenAPI document as the next version."""
        if not {"openapi", "driftguard"} & document.keys():
            raise HTTPException(422, "body must be an OpenAPI 3.x document or a DriftGuard export")
        try:
            parsed = parse_document(document)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise HTTPException(422, f"cannot read contract: {exc}") from None
        contract = type(parsed)(service, parsed.endpoints, label or parsed.label, parsed.source)
        stored, created = registry.save(contract)
        body = {
            "version": stored.version,
            "created": created,
            "fingerprint": stored.contract.fingerprint,
        }
        return JSONResponse(body, status_code=201 if created else 200)

    @app.get("/api/services/{service}/diff")
    def diff(service: str, old: int | None = None, new: int | None = None) -> dict[str, Any]:
        return report_for(service, old, new).to_dict()

    @app.get("/services/{service}", response_class=HTMLResponse)
    def report(service: str, old: int | None = None, new: int | None = None) -> str:
        return render_html(report_for(service, old, new))

    @app.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        return _dashboard({name: registry.versions(name) for name in registry.services()})

    return app


def _dashboard(services: dict[str, list[StoredContract]]) -> str:
    panels, unstable = [], 0
    for name, versions in services.items():
        rows = []
        for i, stored in enumerate(versions):
            status, link = chip("mute", "baseline"), ""
            if i:
                step = compare(versions[i - 1].contract, stored.contract, Policy())
                breaking = step.count(Severity.BREAKING)
                unstable += bool(breaking)
                status = (
                    chip("bad", f"{breaking} breaking") if breaking else chip("good", step.semver)
                )
                href = f"/services/{escape(name)}?old={stored.version - 1}&new={stored.version}"
                link = f'<a href="{href}">View changes</a>'
            rows.append(
                f"<tr><td>{escape(stored.name)}</td><td>{escape(stored.created_at)}</td>"
                f'<td class="n">{len(stored.contract.endpoints)}</td>'
                f'<td class="n">{stored.contract.field_count}</td><td>{status}</td>'
                f"<td>{link}</td></tr>"
            )
        panels.append(
            f'<section><h2>{escape(name)}</h2><div class="panel scroll"><table><thead><tr>'
            '<th>Version</th><th>Recorded</th><th class="n">Endpoints</th><th class="n">Fields</th>'
            f"<th>Compared with previous</th><th></th></tr></thead><tbody>{''.join(reversed(rows))}"
            "</tbody></table></div></section>"
        )
    total = sum(map(len, services.values()))
    empty = (
        '<p class="lede">The registry is empty. Publish a contract with '
        "<code>POST /api/services/{name}/versions</code>.</p>"
    )
    return page(
        title="DriftGuard registry",
        headline=f"{plural(unstable, 'release')} broke compatibility"
        if unstable
        else "No breaking releases recorded",
        intro="Every contract version published to this registry, newest first.",
        stats={"Services": len(services), "Contract versions": total},
        body="".join(panels) or empty,
        footer='API documentation is at <a href="/docs">/docs</a>.',
        band=BAND,
    )
