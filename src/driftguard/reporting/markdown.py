"""Markdown summary sized for a pull-request comment."""

from __future__ import annotations

from driftguard.diff import Change
from driftguard.policy import Report
from driftguard.rules import Severity


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _row(change: Change) -> str:
    path = change.path.removeprefix("$.") or "-"
    users = ", ".join(change.consumers) or "-"
    return (
        f"| `{change.rule.id}` | `{change.endpoint}` | `{_cell(path)}` "
        f"| {_cell(change.message)} | {users} |"
    )


def render_markdown(report: Report) -> str:
    verdict = "FAILED" if report.failed else "PASSED"
    lines = [
        f"## Contract check {verdict}: {report.new.service}",
        "",
        f"`{report.old_name}` compared with `{report.new_name}`. "
        f"Suggested version bump: **{report.semver}**.",
        "",
        "| Breaking | Risky | Safe | Waived |",
        "|---:|---:|---:|---:|",
        f"| {report.count(Severity.BREAKING)} | {report.count(Severity.RISKY)} "
        f"| {report.count(Severity.SAFE)} | {report.waived} |",
    ]
    for severity in (Severity.BREAKING, Severity.RISKY):
        changes = [c for c in report.changes if c.severity is severity and c.effective]
        if changes:
            lines += [
                "",
                f"### {severity.label.capitalize()}",
                "",
                "| Rule | Endpoint | Field | Change | Affects |",
                "|---|---|---|---|---|",
                *map(_row, changes),
            ]
    if waived := [c for c in report.changes if c.waived]:
        lines += ["", "### Waived", ""]
        lines += [f"- `{c.rule.id}` {c.endpoint} `{c.path}`: {c.waived}" for c in waived]
    return "\n".join(lines) + "\n"
