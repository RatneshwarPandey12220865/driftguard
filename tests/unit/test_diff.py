import pytest

from driftguard.diff import diff_contracts, diff_nodes
from driftguard.infer import infer
from driftguard.model import Contract, Direction, Endpoint, Node
from driftguard.rules import Severity

RESPONSE, REQUEST = Direction.RESPONSE, Direction.REQUEST


def obj(required=(), **properties):
    return Node(types=frozenset({"object"}), properties=properties, required=frozenset(required))


def scalar(*types, **kw):
    return Node(types=frozenset(types), **kw)


STR, INT, NUM = scalar("string"), scalar("integer"), scalar("number")


def rule_names(old, new, direction):
    return [c.rule.name for c in diff_nodes(old, new, direction)]


# The same edit, judged from both sides. This table is the heart of the specification.
@pytest.mark.parametrize(
    ("old", "new", "response_rule", "request_rule"),
    [
        pytest.param(
            obj(a=STR), obj(["a"], a=STR),
            "response-field-now-required", "request-field-now-required", id="optional-to-required",
        ),
        pytest.param(
            obj(["a"], a=STR), obj(a=STR),
            "response-field-now-optional", "request-field-now-optional", id="required-to-optional",
        ),
        pytest.param(
            obj(), obj(["zz"], zz=STR),
            "response-field-added", "request-required-field-added", id="required-field-added",
        ),
        pytest.param(
            obj(), obj(zz=STR),
            "response-field-added", "request-optional-field-added", id="optional-field-added",
        ),
        pytest.param(
            obj(a=STR), obj(),
            "response-field-removed", "request-field-removed", id="field-removed",
        ),
        pytest.param(INT, NUM, "response-type-widened", "request-type-widened", id="int-to-number"),
        pytest.param(NUM, INT, "response-type-narrowed", "request-type-narrowed", id="number-to-int"),
        pytest.param(STR, INT, "response-type-changed", "request-type-narrowed", id="str-to-int"),
        pytest.param(
            STR, scalar("string", "null"),
            "response-now-nullable", "request-type-widened", id="became-nullable",
        ),
        pytest.param(
            scalar("string", "null"), STR,
            "response-type-narrowed", "request-type-narrowed", id="no-longer-nullable",
        ),
        pytest.param(
            scalar("string", enum=("a",)), scalar("string", enum=("a", "b")),
            "response-enum-value-added", "request-enum-value-added", id="enum-grew",
        ),
        pytest.param(
            scalar("string", enum=("a", "b")), scalar("string", enum=("a",)),
            "response-enum-value-removed", "request-enum-value-removed", id="enum-shrank",
        ),
        pytest.param(
            scalar("string", bounds={"maxLength": 50}), scalar("string", bounds={"maxLength": 20}),
            "response-constraint-tightened", "request-constraint-tightened", id="max-lowered",
        ),
        pytest.param(
            scalar("integer", bounds={"minimum": 1}), INT,
            "response-constraint-loosened", "request-constraint-loosened", id="min-dropped",
        ),
        pytest.param(
            scalar("string", format="date"), scalar("string", format="date-time"),
            "response-format-changed", "request-format-changed", id="format-changed",
        ),
    ],
)  # fmt: skip
def test_the_same_edit_is_judged_per_direction(old, new, response_rule, request_rule):
    assert rule_names(old, new, RESPONSE) == [response_rule]
    assert rule_names(old, new, REQUEST) == [request_rule]


def test_bounds_are_still_compared_when_integer_widens_to_number():
    """Regression: found by test_diff_properties (seed 39). The bound used to be skipped."""
    old, new = INT, scalar("number", bounds={"minimum": 5})
    assert rule_names(old, new, REQUEST) == [
        "request-type-widened",
        "request-constraint-tightened",
    ]


def test_example_from_the_readme():
    old = infer([{"user_id": 101, "name": "Rahul", "email": "rahul@example.com"}])
    new = infer([{"id": 101, "name": "Rahul"}])
    changes = {c.rule.name: c for c in diff_nodes(old, new, RESPONSE)}
    assert set(changes) == {"response-field-renamed", "response-field-removed"}
    assert changes["response-field-renamed"].message == "'user_id' looks renamed to 'id'"
    assert changes["response-field-removed"].path == "$.email"


def test_changes_inside_arrays_carry_the_full_path():
    old = infer([{"items": [{"sku": "A1", "qty": 1}]}])
    new = infer([{"items": [{"sku": "A1", "qty": "1"}]}])
    (change,) = diff_nodes(old, new, RESPONSE)
    assert (change.path, change.rule.name) == ("$.items[].qty", "response-type-changed")


@pytest.mark.parametrize(
    ("before", "after"), [([], [{"sku": "A1"}]), ([{"sku": "A1"}], [])], ids=["filled", "emptied"]
)
def test_an_empty_list_is_missing_evidence_not_drift(before, after):
    assert diff_nodes(infer([before]), infer([after]), RESPONSE) == []


def test_learning_the_type_behind_a_null_is_not_breaking():
    (change,) = diff_nodes(infer([None]), infer(["Pune"]), RESPONSE)
    assert change.severity is Severity.SAFE


def test_removing_a_request_field_is_breaking_when_unknown_fields_are_rejected():
    old = obj(a=STR, b=INT)
    lenient = obj(a=STR)
    strict = Node(types=frozenset({"object"}), properties={"a": STR}, closed=True)
    assert max(c.severity for c in diff_nodes(old, lenient, REQUEST)) is Severity.RISKY
    changes = {c.rule.name: c.severity for c in diff_nodes(old, strict, REQUEST)}
    assert changes == {
        "request-field-removed": Severity.BREAKING,
        "request-unknown-fields-rejected": Severity.BREAKING,
    }


def contract(*endpoints):
    return Contract("svc", {e.key: e for e in endpoints})


def test_operation_level_changes():
    old = contract(
        Endpoint("GET", "/a", responses={"200": STR, "404": STR}), Endpoint("GET", "/gone")
    )
    new = contract(
        Endpoint("GET", "/a", responses={"204": STR, "409": STR}), Endpoint("GET", "/new")
    )
    found = [(c.rule.name, c.endpoint, c.location) for c in diff_contracts(old, new)]
    assert found == [
        ("success-status-removed", "GET /a", "response 200"),
        ("endpoint-removed", "GET /gone", "operation"),
        ("status-added", "GET /a", "response 204"),
        ("status-added", "GET /a", "response 409"),
        ("error-status-removed", "GET /a", "response 404"),
        ("endpoint-added", "GET /new", "operation"),
    ]


def test_new_required_query_parameter_on_a_bare_endpoint_is_breaking():
    old = contract(Endpoint("GET", "/a"))
    new = contract(Endpoint("GET", "/a", params=obj(["query:tenant"], **{"query:tenant": STR})))
    (change,) = diff_contracts(old, new)
    assert (change.rule.name, change.location) == ("request-required-field-added", "params")
