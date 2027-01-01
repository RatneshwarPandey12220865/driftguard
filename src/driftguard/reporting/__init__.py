"""Report writers: HTML for people, Markdown for pull requests, JSON for machines."""

from __future__ import annotations

import json
from pathlib import Path

from driftguard.policy import Report
from driftguard.reporting.html import render_html
from driftguard.reporting.markdown import render_markdown

__all__ = ["render_html", "render_markdown", "write_reports"]


def write_reports(report: Report, directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    rendered = {
        "html": render_html(report),
        "md": render_markdown(report),
        "json": json.dumps(report.to_dict(), indent=2) + "\n",
    }
    paths = {}
    for extension, text in rendered.items():
        paths[extension] = directory / f"drift-report.{extension}"
        paths[extension].write_text(text, encoding="utf-8")
    return paths
