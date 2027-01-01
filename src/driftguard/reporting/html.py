"""The HTML drift report."""

from __future__ import annotations

from collections import defaultdict
from html import escape

from driftguard.diff import Change
from driftguard.policy import Report
from driftguard.reporting.theme import chip, page
from driftguard.rules import Severity

BAND = "#12355b"
_KIND = {Severity.BREAKING: "bad", Severity.RISKY: "warn", Severity.SAFE: "good"}

_CSS = """
.ledger td:first-child{width:23%}.ledger .was,.ledger .now{width:15%}
.ledger tr.breaking .was code{text-decoration:line-through;text-decoration-color:var(--bad)}
.why{display:block;color:var(--ink2);font-size:13.5px;margin-top:4px}
.where{color:var(--ink2);font-size:13px;display:block}
.ledger tr[hidden],.panel[hidden]{display:none}
"""

_JS = """
const buttons=[...document.querySelectorAll('[data-filter]')];
buttons.forEach(b=>b.addEventListener('click',()=>{
  buttons.forEach(x=>x.setAttribute('aria-pressed',x===b));
  const want=b.dataset.filter;
  document.querySelectorAll('.ledger').forEach(panel=>{
    let shown=0;
    panel.querySelectorAll('tbody tr').forEach(r=>{
      r.hidden=want!=='all'&&r.dataset.severity!==want; if(!r.hidden)shown++;});
    panel.hidden=!shown;});
}));
"""


def plural(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def headline(report: Report) -> str:
    breaking = report.count(Severity.BREAKING)
    hit = sum(1 for changes in report.impact().values() if changes)
    if not report.changes:
        return "The contract has not changed"
    if not breaking:
        return "This version is safe for existing clients"
    text = plural(breaking, "breaking change")
    if report.policy.consumers:
        total = plural(len(report.policy.consumers), "consumer")
        return f"{text}, and {hit} of {total} would stop working"
    return f"{text} found"


def _row(change: Change) -> str:
    kind = "mute" if change.waived else _KIND[change.severity]
    label = "waived" if change.waived else change.severity.label
    name = change.path.removeprefix("$.") or "whole operation"
    extra = ""
    if change.confidence is not None:
        extra += f" Match confidence {change.confidence:.0%}."
    if change.waived:
        extra += f" Waived: {change.waived}."
    if change.consumers:
        extra += f" Affects {', '.join(change.consumers)}."
    before = f"<code>{escape(change.before)}</code>" if change.before else ""
    after = f"<code>{escape(change.after)}</code>" if change.after else ""
    return (
        f'<tr class="{change.severity.label}" data-severity="{label}">'
        f'<td><code>{escape(name)}</code><span class="where">{escape(change.location)}</span></td>'
        f'<td class="was">{before}</td><td class="now">{after}</td>'
        f"<td>{chip(kind, label)}</td>"
        f"<td>{escape(change.message)}"
        f'<span class="why">{change.rule.id}. {escape(change.rule.why + extra)}</span></td></tr>'
    )


def _ledger(report: Report) -> str:
    if not report.changes:
        return ""
    groups: dict[str, list[Change]] = defaultdict(list)
    for change in report.changes:
        groups[change.endpoint].append(change)
    panels = []
    for endpoint, changes in groups.items():
        rows = "".join(_row(c) for c in changes)
        panels.append(
            f'<div class="panel ledger"><header><h3>{escape(endpoint)}</h3></header>'
            '<div class="scroll"><table><thead><tr><th>Field</th><th>Was</th><th>Now</th>'
            f"<th>Verdict</th><th>What it means</th></tr></thead><tbody>{rows}</tbody></table>"
            "</div></div>"
        )
    counts = [(s.label, report.count(s)) for s in reversed(Severity)] + [("waived", report.waived)]
    buttons = '<button data-filter="all" aria-pressed="true">All</button>' + "".join(
        f'<button data-filter="{name}" aria-pressed="false">{name.capitalize()} ({n})</button>'
        for name, n in counts
        if n
    )
    return (
        "<section><h2>Field by field</h2>"
        '<p class="lede">Every difference between the two versions, worst first.</p>'
        f'<div class="bar">{buttons}</div>{"".join(panels)}</section>'
    )


def _impact(report: Report) -> str:
    if not report.policy.consumers:
        return ""
    impact = report.impact()
    rows = []
    for consumer in report.policy.consumers:
        hits = impact[consumer.name]
        paths = dict.fromkeys(c.path.removeprefix("$.") or c.endpoint for c in hits)
        fields = ", ".join(f"<code>{escape(p)}</code>" for p in paths)
        status = chip("bad", "will break") if hits else chip("good", "unaffected")
        rows.append(
            f"<tr><td><strong>{escape(consumer.name)}</strong></td><td>{escape(consumer.owner)}"
            f'</td><td>{status}</td><td class="n">{len(hits)}</td><td>{fields}</td></tr>'
        )
    return (
        "<section><h2>Who breaks</h2>"
        '<p class="lede">Matched against the fields each registered consumer says it uses.</p>'
        '<div class="panel scroll"><table><thead><tr><th>Consumer</th><th>Owner</th>'
        '<th>Status</th><th class="n">Breaking changes</th><th>Through</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div></section>"
    )


def render_html(report: Report) -> str:
    return page(
        title=f"{report.new.service} drift report",
        headline=headline(report),
        intro=f"{report.new.service}: {report.old_name} compared with {report.new_name}.",
        stats={
            "Gate": "failed" if report.failed else "passed",
            "Suggested version bump": report.semver,
            "Breaking": report.count(Severity.BREAKING),
            "Risky": report.count(Severity.RISKY),
            "Safe": report.count(Severity.SAFE),
            "Endpoints checked": len(report.old.endpoints.keys() | report.new.endpoints.keys()),
        },
        body=_impact(report) + _ledger(report),
        footer=f"Generated by DriftGuard at {escape(report.created_at)}. "
        f"Gate policy: fail on {escape(report.policy.gate.value)}.",
        band=BAND,
        css=_CSS,
        script=_JS,
    )
