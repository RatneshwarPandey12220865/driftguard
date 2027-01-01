from concurrent.futures import ThreadPoolExecutor

import pytest

from driftguard.config import ConfigError, load_config
from driftguard.infer import infer
from driftguard.model import Contract, Endpoint
from driftguard.recorder import RecordError, Sample, record
from driftguard.store import NotFound, Registry


def contract(payload, label=""):
    endpoint = Endpoint("GET", "/x", responses={"200": infer([payload])})
    return Contract("svc", {endpoint.key: endpoint}, label)


def test_only_real_changes_create_a_version(tmp_path):
    registry = Registry(tmp_path / "db.sqlite")
    first, created = registry.save(contract({"a": 1}, "v1"))
    assert (first.version, created) == (1, True)
    # Different values and a different label, but the same shape.
    same, created = registry.save(contract({"a": 2}, "v2"))
    assert (same.version, created) == (1, False)
    second, _ = registry.save(contract({"a": "1"}))
    assert second.version == 2
    assert registry.get("svc").contract == second.contract
    assert registry.get("svc", 1).name == "#1 (v1)"


def test_concurrent_writers_never_share_a_version(tmp_path):
    registry = Registry(tmp_path / "db.sqlite")
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(registry.save, contract({f"field_{i}": i})) for i in range(24)]
        versions = sorted(job.result()[0].version for job in jobs)
    assert versions == list(range(1, 25))


def test_missing_contracts_are_reported(tmp_path):
    registry = Registry(tmp_path / "db.sqlite")
    with pytest.raises(NotFound, match="has no contract"):
        registry.get("svc")
    registry.save(contract({"a": 1}))
    with pytest.raises(NotFound, match="version 9"):
        registry.get("svc", 9)


def write(tmp_path, text):
    path = tmp_path / "driftguard.toml"
    path.write_text(text, encoding="utf-8")
    return path


SERVICE = '[service]\nname = "svc"\nbase_url = "http://svc"\n'


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[service", "not valid TOML"),
        ('[service]\nname = "x"', "missing base_url"),
        (SERVICE + "[[probe]]\nmethod = 'GET'", "needs a path"),
        (SERVICE + '[[probe]]\npath = "/u/{id}"', "no value for id"),
        (SERVICE + "[severity]\nnope = 'safe'", "unknown rule"),
        (SERVICE + "fail_on = 'sometimes'", "sometimes"),
        (SERVICE + "[[waiver]]\nrule = 'RS101'", "missing expires, reason"),
        (
            SERVICE + "[[waiver]]\nrule='RS101'\nreason='x'\nexpires='soon'",
            "must be a TOML date",
        ),
        (SERVICE.replace("http://svc", "${DRIFT_UNSET}"), "DRIFT_UNSET"),
    ],
    ids=[
        "bad-toml",
        "no-base-url",
        "probe-no-path",
        "probe-no-param",
        "unknown-rule",
        "bad-fail-on",
        "waiver-incomplete",
        "waiver-bad-date",
        "unset-variable",
    ],
)
def test_config_errors_point_at_the_mistake(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        load_config(write(tmp_path, text))


PROBES = (
    SERVICE
    + """
[[probe]]
path = "/users/{id}"
args = { id = [1, 2, 404] }
query = { full = "yes" }
headers = { Authorization = "Bearer ${DRIFT_TOKEN}" }
[[probe]]
method = "POST"
path = "/users"
bodies = [{ name = "a" }, { name = "b", age = 3 }]
"""
)


def test_recorder_expands_probes_and_merges_samples(tmp_path, monkeypatch):
    monkeypatch.setenv("DRIFT_TOKEN", "t0ken")
    calls = []

    def fake(method, url, headers, body):
        calls.append((method, url, headers.get("Authorization")))
        if method == "POST":
            return Sample(204, None, is_json=False)
        if "404" in url:
            return Sample(404, {"detail": "no"})
        return Sample(200, {"id": 1} if "/1" in url else {"id": 2, "nick": "z"})

    got = record(load_config(write(tmp_path, PROBES)), "v1", fake)
    assert calls[0] == ("GET", "http://svc/users/1?full=yes", "Bearer t0ken")
    assert len(calls) == 5
    users = got.endpoints["GET /users/{id}"]
    assert set(users.responses) == {"200", "404"}
    assert users.responses["200"].required == {"id"}
    create = got.endpoints["POST /users"]
    assert create.request.required == {"name"}
    assert create.responses["204"].unknown


def test_a_failing_service_is_never_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("DRIFT_TOKEN", "x")
    config = load_config(write(tmp_path, PROBES))
    with pytest.raises(RecordError, match="returned 503"):
        record(config, transport=lambda *_: Sample(503, {}))


def test_recording_needs_probes(tmp_path):
    with pytest.raises(RecordError, match="nothing to record"):
        record(load_config(write(tmp_path, SERVICE)))
