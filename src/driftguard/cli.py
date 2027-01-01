"""Command line interface.

Exit codes are part of the public API because CI depends on them:
``0`` compatible, ``1`` the gate failed, ``2`` the check itself could not run.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from driftguard import __version__
from driftguard.config import ConfigError, load_config
from driftguard.policy import Gate, Policy, Report
from driftguard.recorder import RecordError, record
from driftguard.reporting import render_markdown, write_reports
from driftguard.rules import RULES, Severity
from driftguard.service import compare, load_document
from driftguard.store import NotFound, Registry
from driftguard.validate import validate

OK, FAILED, ERROR = 0, 1, 2
_MARK = {Severity.BREAKING: "x", Severity.RISKY: "!", Severity.SAFE: "+"}


def _print_report(report: Report) -> None:
    print(f"{report.new.service}: {report.old_name} -> {report.new_name}")
    for change in report.changes:
        mark = "~" if change.waived else _MARK[change.severity]
        where = f"{change.endpoint} [{change.location}]"
        print(f"  {mark} {change.rule.id} {where} {change.path}\n      {change.message}")
        if change.consumers:
            print(f"      affects: {', '.join(change.consumers)}")
        if change.waived:
            print(f"      waived: {change.waived}")
    counts = ", ".join(f"{report.count(s)} {s.label}" for s in reversed(Severity))
    print(f"\n{counts}, {report.waived} waived. Suggested bump: {report.semver}.")
    print("RESULT: " + ("FAIL" if report.failed else "PASS"))


def cmd_record(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    stored, created = Registry(config.database).save(record(config, args.label))
    shape = f"{len(stored.contract.endpoints)} endpoints, {stored.contract.field_count} fields"
    if created:
        print(f"Recorded {config.service} {stored.name}: {shape}.")
    else:
        print(f"No change since {stored.name}: {shape}.")
    return OK


def cmd_check(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    registry = Registry(config.database)
    baseline = registry.get(config.service, args.against)
    report = compare(
        baseline.contract, record(config, args.label), config.policy, baseline.name,
        args.label or "live service",
    )  # fmt: skip
    registry.save_check(config.service, report.to_dict())
    paths = write_reports(report, Path(args.out) if args.out else config.reports)
    _print_report(report)
    print(f"Report: {paths['html']}")
    return FAILED if report.failed else OK


def cmd_diff(args: argparse.Namespace) -> int:
    policy = load_config(args.config).policy if args.config else Policy()
    if args.fail_on:
        policy = Policy(Gate(args.fail_on), policy.overrides, policy.consumers, policy.waivers)
    old, new = load_document(args.old), load_document(args.new)
    report = compare(old, new, policy, Path(args.old).name, Path(args.new).name)
    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    elif args.format == "markdown":
        print(render_markdown(report))
    else:
        _print_report(report)
    if args.out:
        write_reports(report, Path(args.out))
    return FAILED if report.failed else OK


def cmd_history(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    versions = Registry(config.database).versions(config.service)
    if not versions:
        print(f"No contracts recorded for {config.service} yet. Run: driftguard record")
        return OK
    previous = None
    for stored in versions:
        note = "baseline"
        if previous:
            step = compare(previous.contract, stored.contract, config.policy)
            note = f"{step.semver} ({step.count(Severity.BREAKING)} breaking)"
        print(f"{stored.name:<16} {stored.created_at}  {stored.contract.fingerprint}  {note}")
        previous = stored
    return OK


def cmd_export(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    stored = Registry(config.database).get(config.service, args.version)
    print(json.dumps(stored.contract.to_dict(), indent=2))
    return OK


def cmd_verify(args: argparse.Namespace) -> int:
    contract = load_document(args.contract)
    endpoint = contract.endpoints.get(args.endpoint)
    if endpoint is None:
        raise ValueError(f"no endpoint {args.endpoint!r}; known: {', '.join(contract.endpoints)}")
    if args.status not in endpoint.responses:
        raise ValueError(f"{args.endpoint} does not document status {args.status}")
    payload = json.loads(Path(args.payload).read_text(encoding="utf-8"))
    violations = validate(endpoint.responses[args.status], payload)
    for violation in violations:
        print(f"  x {violation}")
    print("RESULT: " + (f"FAIL, {len(violations)} violations" if violations else "PASS"))
    return FAILED if violations else OK


def cmd_rules(_: argparse.Namespace) -> int:
    for rule in RULES.values():
        print(f"{rule.id}  {rule.severity.label:<9} {rule.name:<32} {rule.why}")
    return OK


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn

        from driftguard.server import create_app
    except ImportError:
        raise ValueError("the server needs extras: pip install driftguard[server]") from None
    uvicorn.run(create_app(args.db), host=args.host, port=args.port)
    return OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="driftguard", description=__doc__.split("\n")[0])
    parser.add_argument("--version", action="version", version=f"driftguard {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler, help_: str, config: bool = True) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_)
        sub.set_defaults(handler=handler)
        if config:
            sub.add_argument("-c", "--config", default="driftguard.toml")
        return sub

    sub = add("record", cmd_record, "probe the service and store a contract version")
    sub.add_argument("--label", default="", help="for example a git tag")

    sub = add("check", cmd_check, "probe the service and compare it with the registry")
    sub.add_argument("--against", type=int, help="baseline version (default: latest)")
    sub.add_argument("--label", default="")
    sub.add_argument("--out", help="report directory")

    sub = add("diff", cmd_diff, "compare two OpenAPI, contract or example JSON files", config=False)
    sub.add_argument("old")
    sub.add_argument("new")
    sub.add_argument("-c", "--config", help="take consumers, waivers and overrides from here")
    sub.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    sub.add_argument("--fail-on", choices=[g.value for g in Gate])
    sub.add_argument("--out", help="also write report files here")

    add("history", cmd_history, "list recorded versions")
    sub = add("export", cmd_export, "print a stored contract as JSON")
    sub.add_argument("--version", type=int)

    sub = add("verify", cmd_verify, "check one JSON payload against a contract", config=False)
    sub.add_argument("contract")
    sub.add_argument("payload")
    sub.add_argument("--endpoint", required=True, help='for example "GET /users/{id}"')
    sub.add_argument("--status", default="200")

    add("rules", cmd_rules, "list every rule", config=False)

    sub = add("serve", cmd_serve, "run the registry API and dashboard", config=False)
    sub.add_argument("--db", default=".driftguard/contracts.db")
    sub.add_argument("--host", default="127.0.0.1")
    sub.add_argument("--port", type=int, default=8080)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (ConfigError, RecordError, NotFound, ValueError, OSError) as exc:
        print(f"driftguard: {exc}", file=sys.stderr)
        return ERROR
