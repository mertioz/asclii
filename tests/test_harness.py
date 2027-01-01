"""Contrôles du journal, des scénarios et des rapports sur données de test."""

import io
import json
import zipfile

import pytest
from rich.console import Console

from asclii import cyber
from asclii.application import App
from asclii.common import Problem
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), width=145))
    app = App(env.store, ui, env.s, permission="full", client=env.client)
    yield app
    app.close()


def call(name, cid, **args):
    return {"type": "function_call", "name": name, "call_id": cid, "arguments": json.dumps(args)}


def response(*calls):
    return {"status": "completed", "output": list(calls), "output_text": "" if calls else "Fini"}


def test_tool_trace_persists_verified_vs_failed(app, env):
    env.replies.extend(
        [
            response(call("write_file", "1", path="test.txt", content="Bonjour")),
            response(
                call("verify_file", "2", path="test.txt", check="contains", expected="non présent"),
                call("verify_file", "3", path="test.txt", check="equals", expected="Bonjour"),
                call("harness_status", "4"),
            ),
            response(),
        ]
    )
    assert app.ask("Crée et contrôle le fichier") == "Fini"
    events = env.store.get(app.s.id).turns[-1]["trace"]
    assert [row["status"] for row in events] == ["exécuté", "échec", "vérifié", "exécuté"]
    assert all(e["ms"] >= 0 for e in events)
    payload = json.loads(env.requests[-1].content)
    summary = json.loads(payload["input"][-1]["output"])
    assert summary["outcomes"]["vérifié"] == 1 and summary["recent_errors"]
    app.execute("/harness 1")
    app.execute("/harness export actions.json")
    assert json.loads(env.ws.read("actions.json"))["events"] == events
    assert "Bonjour" not in env.ws.read("actions.json")
    with pytest.raises(Problem):
        app.execute("/harness export actions.json")


def test_failed_browser_step_invalidates_remaining_batch(app, env, monkeypatch):
    attempted = []

    def run(ws, **args):
        attempted.append(args["action"])
        if args["action"] == "click":
            raise Problem("Référence périmée")
        return "état actuel"

    monkeypatch.setattr(app.browser, "run", run)

    def action(cid, op):
        return call("browser", cid, action=op, tab="", target="t1-1.e9", value="texte privé")

    env.replies.extend(
        [response(action("a", "click"), action("b", "fill")), response(action("c", "snapshot")), response()]
    )
    app.ask("Teste le dialogue")
    assert attempted == ["click", "snapshot"]
    events = app.s.turns[-1]["trace"]
    assert [e["status"] for e in events] == ["échec", "ignoré", "exécuté"]
    assert "texte privé" not in str(events)


def test_modes_and_command_discovery(app, env):
    assert {"browser", "cyber", "verify_file", "harness_status"} <= app.toolbox().index.keys()
    for line in ("/browser", "/browser list", "/harness", "/cyber", "/help browser", "/help cyber"):
        app.execute(line)
    assert app.browser.driver is None
    app.permission = "read"
    for line in (
        "/browser open https://example.org",
        "/cyber baseline",
        "/cyber inventory . --out file.json",
    ):
        with pytest.raises(Problem):
            app.execute(line)
    assert not ({"browser", "cyber"} & app.toolbox().index.keys())
    assert not env.requests


def test_audit_secret_and_configuration(app, env):
    secret = "sk-proj-" + ("DummyOnly123" * 3)
    (env.root / "source.txt").write_text("ligne1\n" + secret)
    (env.root / "Dockerfile").write_text("FROM local:latest\nUSER root")
    (env.root / "job.yml").write_text("permissions: write-all\nprivileged: true")
    (env.root / ".env").write_text("PRIVATE_VALUE=" + secret)
    (env.root / "data.bin").write_bytes(b"\0a\0")
    app.execute("/cyber audit . --out bilan.json")
    data = json.loads(env.ws.read("bilan.json"))
    assert {f["rule"] for f in data["findings"]} >= {
        "possible_secret",
        "container_root",
        "workflow_write_all",
        "privileged_option",
        "image_latest",
    }
    assert "data.bin" in data["skipped"] and ".env" not in str(data) and secret not in str(data)
    assert secret not in app.ui.console.file.getvalue()
    assert not env.requests


def test_sbom_and_agent_reports(app, env):
    (env.root / "requirements.lock").write_text("pytest==9.1.0\n")
    (env.root / "package-lock.json").write_text(
        json.dumps({"packages": {"node_modules/pkg": {"version": "1.0.0"}}})
    )
    (env.root / "Cargo.lock").write_text('[[package]]\nname="test"\nversion="1.0"\n')
    (env.root / "pyproject.toml").write_text('[project]\ndependencies=["example>=1"]')
    (env.root / "go.mod").write_text("require example.org/pkg v1.2.3")
    env.replies.extend(
        [
            response(call("cyber", "one", action="sbom", target=".", option="", output="sbom.json")),
            response(),
        ]
    )
    app.ask("Inventorie les dépendances")
    data = json.loads(env.ws.read("sbom.json"))
    assert data["bomFormat"] == "CycloneDX"
    assert {c["name"] for c in data["components"]} == {
        "pytest",
        "pkg",
        "test",
        "example",
        "example.org/pkg",
    }
    assert next(c["version"] for c in data["components"] if c["name"] == "pytest") == "9.1.0"
    assert "version" not in next(c for c in data["components"] if c["name"] == "example")
    assert app.s.turns[-1]["trace"][0]["action"] == "cyber.sbom"


def test_named_baseline_and_diff(app, env):
    for name in ("notes.md", "test.py"):
        (env.root / name).write_text("avant")
    app.execute("/cyber baseline . --option v1")
    with pytest.raises(Problem):
        app.execute("/cyber baseline . --option v1")
    (env.root / "notes.md").write_text("après")
    (env.root / "test.py").unlink()
    (env.root / "test.rs").write_text("nouveau")
    result = json.loads(app.execute("/cyber diff . --option v1"))
    assert result == {
        "baseline": "v1",
        "added": ["test.rs"],
        "removed": ["test.py"],
        "modified": ["notes.md"],
    }
    assert len(json.loads(app.execute("/cyber hash test.rs"))["sha256"]) == 64


def test_logs_indicators_and_reports(app, env):
    (env.root / "logs.txt").write_text("failed login\nexample.invalid denied\nHTTP 403\n")
    (env.root / "ioc.txt").write_text("# Test\nExample.invalid")
    data = json.loads(app.execute("/cyber logs logs.txt"))
    assert data["counts"]["auth_failure"] == 1 and data["sample_lines"]["denied"] == [3]
    data = json.loads(app.execute("/cyber indicators . --option ioc.txt"))
    assert data["findings"] == [{"rule": "indicator", "id": 2, "file": "logs.txt", "line": 2}]
    (env.root / "report.har").write_text(
        json.dumps(
            {
                "log": {
                    "entries": [
                        {"request": {"url": "http://site.test/?p=privé"}, "response": {"status": 200}}
                    ]
                }
            }
        )
    )
    data = json.loads(app.execute("/cyber har report.har"))
    assert data["http"] == 1 and data["hosts"] == {"site.test": 1} and "privé" not in str(data)
    (env.root / "file.sarif").write_text(
        json.dumps({"runs": [{"results": [{"ruleId": "A", "level": "error"}]}]})
    )
    assert json.loads(app.execute("/cyber sarif file.sarif"))["rules"] == {"A": 1}
    with zipfile.ZipFile(env.root / "archive.zip", "w") as archive:
        archive.writestr("../test.txt", "exemple")
    assert json.loads(app.execute("/cyber archive archive.zip"))["unsafe_paths"] == ["../test.txt"]
    assert not (env.root.parent / "test.txt").exists()
    for op in ("archive", "har", "sarif"):
        with pytest.raises(Problem):
            cyber.run(env.ws, env.home, op, "logs.txt")


def test_scenario_validates_before_effect_and_stops_on_failure(app, env):
    first = {"tool": "cyber", "action": "inventory", "output": "out.json"}
    path = env.root / "steps.json"
    path.write_text(json.dumps([first, {"tool": "unknown"}]))
    with pytest.raises(Problem):
        app.execute("/harness run steps.json")
    assert not (env.root / "out.json").exists()
    path.write_text(
        json.dumps(
            [
                first,
                {"tool": "verify_file", "check": "json", "path": "out.json"},
                {"tool": "verify_file", "check": "missing", "path": "out.json"},
                {**first, "output": "later.json"},
            ]
        )
    )
    with pytest.raises(Problem, match="Étape 3"):
        app.execute("/harness run steps.json")
    assert not (env.root / "later.json").exists()
    assert [e["status"] for e in app.last_run["trace"]] == ["exécuté", "vérifié", "échec"]
    app.execute("/harness export bilan.json")
    assert len(json.loads(env.ws.read("bilan.json"))["events"]) == 3
    assert not env.requests


def test_integrity_inventory_and_checksums(env, app):
    import hashlib

    for name in ("a.txt", "b.txt"):
        (env.root / name).write_text("identique", encoding="utf-8")
    sha = hashlib.sha256(b"identique").hexdigest()
    (env.root / "SHA256SUMS").write_text(f"{sha}  a.txt\n{sha} *b.txt\n{sha}  c.txt")
    assert json.loads(app.execute("/cyber checksums SHA256SUMS"))["mismatches"] == 1
    assert json.loads(app.execute("/cyber duplicates ."))["duplicates"] == [["a.txt", "b.txt"]]
    data = json.loads(app.execute("/cyber timeline ."))
    assert data["files"] == 3 and len(data["timeline"]) == 3
    (env.root / "SHA256SUMS").write_text(f"{sha}  ../secret")
    with pytest.raises(Problem):
        app.execute("/cyber checksums SHA256SUMS")


def test_scenario_checks_json_report(env, app):
    path = env.root / "run.json"
    steps = [{"tool": "cyber", "action": "secrets", "assert": {"findings_count": 0}}]
    path.write_text(json.dumps(steps))
    app.execute("/harness run run.json")
    assert app.last_run["trace"][0]["status"] == "vérifié"
    (env.root / "config.py").write_text("password='123456789-test'")
    with pytest.raises(Problem, match="findings_count"):
        app.execute("/harness run run.json")
    assert app.last_run["trace"][0]["status"] == "échec"
    assert not env.requests


def test_cli_native_cyber_options(env, monkeypatch):
    import sys

    from asclii import main

    monkeypatch.chdir(env.root)
    monkeypatch.setattr(sys, "argv", ["asclii", "cyber", "sbom", ".", "--out", "rapport local.json"])
    assert main.main() == 0
    assert json.loads(env.ws.read("rapport local.json"))["bomFormat"] == "CycloneDX"


def test_revalidation_after_new_edit(app, env):
    env.replies.extend(
        [
            response(call("write_file", "1", path="etat.txt", content="v1")),
            response(call("verify_file", "2", path="etat.txt", check="equals", expected="v1")),
            response(call("write_file", "3", path="etat.txt", content="v2")),
            response(call("harness_status", "4")),
            response(),
        ]
    )
    app.ask("Mets à jour")
    summary = json.loads(json.loads(env.requests[-1].content)["input"][-1]["output"])
    assert summary["unchecked_files"] == ["etat.txt"]
