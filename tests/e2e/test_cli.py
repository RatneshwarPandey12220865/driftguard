"""Drives the real CLI, against real servers where marked e2e."""

import json

import pytest

from driftguard.cli import main


def dump(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


@pytest.fixture
def payloads(tmp_path):
    old = dump(tmp_path / "old.json", {"user_id": 101, "name": "R", "email": "r@example.com"})
    new = dump(tmp_path / "new.json", {"id": 101, "name": "R"})
    return old, new


def test_diff_two_payloads(payloads, capsys, tmp_path):
    assert main(["diff", *payloads, "--out", str(tmp_path / "out")]) == 1
    assert "'user_id' looks renamed to 'id'" in capsys.readouterr().out
    report = json.loads((tmp_path / "out/drift-report.json").read_text())
    assert report["summary"] == {"breaking": 2, "risky": 0, "safe": 0, "waived": 0}


def test_diff_formats_and_gate_override(payloads, capsys):
    assert main(["diff", *payloads, "--fail-on", "never", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == "pass"
    assert main(["diff", *payloads, "--format", "markdown"]) == 1
    assert "## Contract check FAILED" in capsys.readouterr().out


def test_problems_with_the_check_itself_exit_with_2(tmp_path, capsys):
    assert main(["check", "-c", str(tmp_path / "missing.toml")]) == 2
    assert "does not exist" in capsys.readouterr().err
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert main(["diff", str(bad), str(bad)]) == 2
    assert main(["diff", str(tmp_path / "nope.json"), str(bad)]) == 2


def test_an_unreachable_service_exits_with_2(tmp_path, capsys):
    config = tmp_path / "driftguard.toml"
    config.write_text(
        '[service]\nname="x"\nbase_url="http://127.0.0.1:9"\ntimeout=1\n[[probe]]\npath="/"\n',
        encoding="utf-8",
    )
    assert main(["record", "-c", str(config)]) == 2
    assert "failed" in capsys.readouterr().err
    assert main(["history", "-c", str(config)]) == 0
    assert "No contracts recorded" in capsys.readouterr().out


def test_rules_lists_the_catalogue(capsys):
    assert main(["rules"]) == 0
    assert "RQ201" in capsys.readouterr().out


@pytest.mark.e2e
def test_release_story_against_live_servers(tmp_path, capsys):
    """v1 is recorded, v1.1 passes, v2 is stopped - the same story as the demo."""
    import run_demo

    text = (run_demo.DEMO / "driftguard.toml").read_text(encoding="utf-8")
    config = tmp_path / "driftguard.toml"
    config.write_text(text, encoding="utf-8")
    args = ["-c", str(config)]

    with run_demo.shop("v1"):
        assert main(["record", *args, "--label", "v1"]) == 0
        assert main(["check", *args]) == 0  # the same version never drifts from itself
        assert main(["record", *args]) == 0
    with run_demo.shop("v1.1"):
        assert main(["check", *args]) == 0
    with run_demo.shop("v2"):
        assert main(["check", *args]) == 1

    report = json.loads((tmp_path / "output/drift-report.json").read_text(encoding="utf-8"))
    assert report["impact"] == {"mobile-app": 3, "billing-worker": 3, "warehouse-sync": 0}
    found = {(c["rule"], c["path"]) for c in report["changes"]}
    assert {("RS103", "$.user_id"), ("RS101", "$.email"), ("RS108", "$[].created_at")} <= found

    capsys.readouterr()
    assert main(["export", *args]) == 0
    exported = tmp_path / "contract.json"
    exported.write_text(capsys.readouterr().out, encoding="utf-8")

    good = dump(tmp_path / "good.json", {"detail": "no such user"})
    bad = dump(tmp_path / "bad.json", {"detail": 5})
    check = ["--endpoint", "GET /users/{user_id}", "--status", "404"]
    assert main(["verify", str(exported), good, *check]) == 0
    assert main(["verify", str(exported), bad, *check]) == 1
    assert main(["verify", str(exported), bad, "--endpoint", "GET /nope"]) == 2
    assert main(["verify", str(exported), bad, *check[:2], "--status", "418"]) == 2
