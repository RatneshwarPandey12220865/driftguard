import datetime as dt

import pytest

from driftguard.infer import infer
from driftguard.model import Contract, Endpoint
from driftguard.policy import Consumer, Gate, Policy, Waiver, parse_overrides
from driftguard.reporting import render_html, render_markdown
from driftguard.rules import Severity
from driftguard.service import compare

KEY = "GET /users"


def contract(payload, label):
    endpoint = Endpoint("GET", "/users", responses={"200": infer([payload])})
    return Contract("users", {KEY: endpoint}, label)


OLD = contract({"id": 1, "email": "a@b.com", "address": {"city": "Pune"}}, "v1")
NO_EMAIL = contract({"id": 1, "address": {"city": "Pune"}}, "v2")


def consumer(*fields):
    return Consumer("app", "team", {KEY: fields})


def waiver(expires):
    return Waiver("RS101", "agreed", expires, KEY, "email")


@pytest.mark.parametrize(
    ("fields", "affected"),
    [(("email",), True), (("id",), False), (("address.city",), False)],
)
def test_only_consumers_that_read_the_field_are_affected(fields, affected):
    report = compare(OLD, NO_EMAIL, Policy(consumers=(consumer(*fields),)))
    assert bool(report.impact()["app"]) is affected


def test_losing_a_parent_object_affects_readers_of_its_children():
    new = contract({"id": 1, "email": "a@b.com"}, "v2")
    report = compare(OLD, new, Policy(consumers=(consumer("address.city"),)))
    assert len(report.impact()["app"]) == 1


@pytest.mark.parametrize(
    ("gate", "fields", "fails"),
    [
        (Gate.BREAKING, ("id",), True),
        (Gate.IMPACTING, ("id",), False),
        (Gate.IMPACTING, ("email",), True),
        (Gate.NEVER, ("email",), False),
        (Gate.RISKY, ("id",), True),
    ],
)
def test_gate_policies(gate, fields, fails):
    report = compare(OLD, NO_EMAIL, Policy(gate, consumers=(consumer(*fields),)))
    assert report.failed is fails


def test_a_waiver_works_until_it_expires():
    policy = Policy(waivers=(waiver(dt.date(2027, 3, 31)),))
    changes = compare(OLD, NO_EMAIL, Policy()).changes
    assert not policy.fails(policy.apply(changes, today=dt.date(2027, 3, 31)))
    assert policy.fails(policy.apply(changes, today=dt.date(2027, 4, 1)))


def test_a_waiver_does_not_hide_the_major_bump():
    report = compare(OLD, NO_EMAIL, Policy(waivers=(waiver(dt.date.max),)))
    assert (report.failed, report.semver, report.waived) == (False, "major", 1)


def test_severity_can_be_overridden():
    policy = Policy(overrides=parse_overrides({"response-field-removed": "safe"}))
    report = compare(OLD, NO_EMAIL, policy)
    assert not report.failed
    with pytest.raises(ValueError, match="unknown rule"):
        parse_overrides({"nope": "safe"})
    with pytest.raises(ValueError, match="unknown severity"):
        parse_overrides({"RS101": "meh"})


@pytest.mark.parametrize(
    ("new", "bump"),
    [
        (OLD, "none"),
        (contract({"id": 1, "email": "a@b.com", "address": {"city": "x"}, "zz": 1}, "v2"), "minor"),
        (NO_EMAIL, "major"),
    ],
)
def test_semver_advice(new, bump):
    assert compare(OLD, new, Policy()).semver == bump


def test_reports_name_the_change_and_escape_markup():
    hostile = contract({"id": 1, "email": "a@b.com", "<script>alert(1)</script>": 1}, "v2")
    page = render_html(compare(OLD, hostile, Policy()))
    assert "<script>alert(1)" not in page
    assert "&lt;script&gt;" in page

    text = render_markdown(compare(OLD, NO_EMAIL, Policy(consumers=(consumer("email"),))))
    assert "FAILED" in text
    assert "| `RS101` | `GET /users` | `email` | 'email' was removed | app |" in text


def test_severities_are_ordered():
    assert Severity.SAFE < Severity.RISKY < Severity.BREAKING
