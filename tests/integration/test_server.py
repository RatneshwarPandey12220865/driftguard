import pytest
from fastapi.testclient import TestClient
from shop_api import create_app as shop

from driftguard.server import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "db.sqlite"))


def publish(client, version):
    document = shop(version).openapi()
    return client.post("/api/services/shop/versions", json=document)


def test_publish_compare_and_view(client):
    assert publish(client, "v1").json()["version"] == 1
    again = publish(client, "v1")
    assert (again.status_code, again.json()["created"]) == (200, False)
    assert publish(client, "v2").status_code == 201

    diff = client.get("/api/services/shop/diff").json()
    assert (diff["result"], diff["semver"]) == ("fail", "major")
    assert {c["rule"] for c in diff["changes"]} >= {"OP001", "OP003"}

    assert "1 release broke compatibility" in client.get("/").text
    assert "Field by field" in client.get("/services/shop?old=1&new=2").text
    assert len(client.get("/api/services/shop/versions").json()) == 2
    assert client.get("/api/services").json() == ["shop"]


def test_errors(client):
    assert client.get("/api/services/nope/versions").status_code == 404
    assert client.get("/api/services/nope/diff").status_code == 404
    assert client.post("/api/services/x/versions", json={"hello": 1}).status_code == 422
    broken = {"driftguard": 1, "service": "x"}
    assert client.post("/api/services/x/versions", json=broken).status_code == 422
    assert "registry is empty" in client.get("/").text
