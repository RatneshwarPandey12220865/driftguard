import pytest

from driftguard.infer import detect_format, infer, json_type
from driftguard.model import Node
from driftguard.validate import validate


def test_a_field_is_required_only_if_every_sample_has_it():
    node = infer([{"a": 1, "b": 2}, {"a": 3}])
    assert node.required == {"a"}
    assert set(node.properties) == {"a", "b"}


def test_null_in_one_sample_makes_the_field_nullable():
    node = infer([{"a": None}, {"a": "x"}])
    assert node.properties["a"].describe() == "string | null"


def test_mixing_integers_and_floats_gives_number():
    assert infer([1, 2.5]).types == {"number"}


def test_array_items_merge_across_all_samples():
    node = infer([[{"a": 1}], [{"a": 2, "b": 1}], []])
    assert node.items.required == {"a"}


def test_booleans_are_not_integers():
    assert json_type(True) == "boolean"


def test_unsupported_values_are_rejected():
    with pytest.raises(TypeError, match="set"):
        infer([{1, 2}])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("3f2504e0-4f89-41d3-9a0c-0305e82c3301", "uuid"),
        ("2026-11-02T10:15:00Z", "date-time"),
        ("2026-11-02", "date"),
        ("rahul@example.com", "email"),
        ("https://example.com/x", "uri"),
        ("just text", None),
        ("2026-11", None),
    ],
)
def test_format_detection(value, expected):
    assert detect_format(value) == expected


def test_one_odd_value_removes_the_format():
    assert infer(["a@b.com", "c@d.com"]).format == "email"
    assert infer(["a@b.com", "none"]).format is None


def test_raw_values_never_reach_the_contract():
    assert "rahul@example.com" not in str(infer([{"email": "rahul@example.com"}]).to_dict())


def test_nodes_survive_a_round_trip():
    node = infer([{"id": 1, "tags": ["a"], "owner": None}, {"id": 2, "tags": []}])
    assert Node.from_dict(node.to_dict()) == node


@pytest.mark.parametrize(
    ("schema", "value", "problem"),
    [
        ({"type": "string"}, 5, "$: expected string, got integer"),
        ({"type": "object", "required": ["a"]}, {}, "$.a: required field is missing"),
        (
            {"type": "object", "additionalProperties": False},
            {"x": 1},
            "$.x: unexpected field",
        ),
        (
            {"type": "array", "items": {"type": "integer"}},
            [1, "2"],
            "$[1]: expected integer, got string",
        ),
        ({"type": "array", "maxItems": 1}, [1, 2], "$: 2 is above maxItems 1"),
        ({"type": "integer", "minimum": 1}, 0, "$: 0 is below minimum 1"),
        ({"type": "string", "enum": ["a"]}, "b", "$: 'b' is not one of ['a']"),
        ({"type": "string", "format": "email"}, "nope", "$: not a valid email"),
    ],
)
def test_validator_explains_what_is_wrong(schema, value, problem):
    assert [str(v) for v in validate(Node.from_dict(schema), value)] == [problem]


def test_validator_accepts_integers_as_numbers_and_null_when_nullable():
    assert validate(Node.from_dict({"type": ["number", "null"]}), 3) == []
    assert validate(Node.from_dict({"type": ["number", "null"]}), None) == []
