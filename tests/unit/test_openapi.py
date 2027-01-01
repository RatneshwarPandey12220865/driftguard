import pytest

from driftguard.diff import diff_contracts
from driftguard.openapi import OpenAPIError, from_openapi


def document(schema, components=None, **operation):
    return {
        "openapi": "3.1.0",
        "info": {"title": "svc", "version": "1.0"},
        "paths": {
            "/x": {
                "get": {
                    "responses": {"200": {"content": {"application/json": {"schema": schema}}}},
                    **operation,
                }
            }
        },
        "components": {"schemas": components or {}},
    }


def node(schema, components=None):
    contract = from_openapi(document(schema, components))
    return contract.endpoints["GET /x"].responses["200"]


def test_references_are_resolved():
    user = {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}
    got = node({"type": "array", "items": {"$ref": "#/components/schemas/User"}}, {"User": user})
    assert got.items.required == {"id"}


def test_recursive_models_terminate():
    tree = {"type": "object", "properties": {"child": {"$ref": "#/components/schemas/Tree"}}}
    got = node({"$ref": "#/components/schemas/Tree"}, {"Tree": tree})
    assert got.properties["child"].unknown


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "string", "nullable": True, "maxLength": 9},
        {"type": ["string", "null"], "maxLength": 9},
        {"anyOf": [{"type": "string", "maxLength": 9}, {"type": "null"}]},
    ],
    ids=["openapi-3.0", "openapi-3.1", "pydantic-optional"],
)
def test_every_spelling_of_nullable_is_equivalent(schema):
    got = node(schema)
    assert got.types == {"string", "null"}
    assert got.bounds == {"maxLength": 9}


def test_all_of_merges_and_any_of_keeps_only_shared_requirements():
    a = {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}
    b = {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "n": {"type": "string"}},
        "required": ["id", "n"],
    }
    assert node({"allOf": [a, b]}).required == {"id", "n"}
    assert node({"anyOf": [a, b]}).required == {"id"}


def test_making_a_query_parameter_required_is_breaking():
    def spec(required):
        param = {
            "in": "query",
            "name": "page",
            "required": required,
            "schema": {"type": "integer"},
        }
        return from_openapi(document({"type": "string"}, parameters=[param]))

    (change,) = diff_contracts(spec(False), spec(True))
    assert (change.rule.id, change.path) == ("RQ205", "$.query:page")


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"swagger": "2.0"}, "3.x"),
        (document({"$ref": "#/components/schemas/Nope"}), "dangling"),
        (document({"$ref": "other.yaml#/X"}), "local"),
    ],
)
def test_bad_documents_are_explained(raw, message):
    with pytest.raises(OpenAPIError, match=message):
        from_openapi(raw)
