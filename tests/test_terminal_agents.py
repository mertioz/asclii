"""Lance de vrais processus ASCLII avec transport local simulé et sans bureau."""

import io
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from rich.console import Console

from asclii import main
from asclii import terminal_agents as ta
from asclii.application import App
from asclii.common import Problem
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), width=144))
    app = App(env.store, ui, env.s, permission="full", client=env.client)
    yield app
    app.close()


@pytest.fixture
def workers(monkeypatch, env):
    # Le programme lancé est celui de la distribution. Seuls l'émulateur et l'API sont simulés.
    stub = """
from asclii.provider import OpenAI
import os
def local(self, body, delta):
    task=body["input"][-1]["content"]
    names={tool.get("name") for tool in body["tools"]}
    assert "terminal_agents" not in names
    assert "OPENAI_API_KEY" not in os.environ
    if task.startswith("Écris"):
        assert "write_file" in names
    else:
        assert "write_file" not in names
    return {"status":"completed","output_text":"Réponse "+task,"usage":{"input_tokens":19,"output_tokens":3}}
OpenAI.response=local
"""
    command = [
        sys.executable,
        "-IB",
        "-c",
        "import sys; sys.path.insert(0,sys.argv.pop(1))\n"
        + stub
        + "\nfrom asclii.main import main; raise SystemExit(main())",
        str(Path(ta.__file__).parents[1]),
        "--terminal-worker",
    ]
    monkeypatch.setattr(ta, "terminal_command", lambda: command)
    spawned = []

    def launch(args, cwd, channel):
        from asclii.common import new_child_env

        child_env = {**new_child_env(), ta._CHANNEL: channel}
        assert env.client.key not in str(args) + str(child_env)
        assert "Ne modifie rien" not in str(args) + str(child_env)
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=child_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        spawned.append(proc.pid)
        return proc

    monkeypatch.setattr(ta, "_launch", launch)
    return spawned


def test_separate_terminal_processes_return_in_order_with_usage(app, env, workers):
    app.execute("/budget tokens 4000")
    tasks = [
        {"agent": "review", "task": "Ne modifie rien\nReste concis", "name": "Relecture"},
        {"agent": "code", "task": "Écris un test"},
    ]
    results = json.loads(app.execute("/terminal " + json.dumps(tasks)))
    assert len(set(workers)) == 2
    assert [r["answer"] for r in results] == ["Réponse " + task["task"] for task in tasks]
    for row in results:
        child = env.store.get(row["session"])
        assert child.parent == app.s.id and child.caps["tokens"] == 2000
        assert child.model == app.s.model and child.agent == row["agent"]
    assert app.s.usage_total()["requests"] == 2
    assert env.store.get(app.s.id).usage_total()["input"] == 38
    assert not env.requests


def test_external_stdin_json(env, workers, monkeypatch, capsys):
    monkeypatch.chdir(env.root)
    monkeypatch.setenv("OPENAI_API_KEY", "test-fake-only-key")
    monkeypatch.setattr(sys, "stdin", io.StringIO('[{"agent":"review","task":"Vérifie le projet"}]'))
    monkeypatch.setattr(sys, "argv", ["asclii", "--json", "terminal", "-"])
    assert main.main() == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    result = next(e for e in events if e["type"] == "terminal_results")
    assert result["results"][0]["answer"] == "Réponse Vérifie le projet"
    assert len(workers) == 1 and "test-fake-only-key" not in str(events)


def test_model_call_roundtrip_and_isolation(app, env, workers):
    tasks = json.dumps([{"agent": "ask", "task": "Question"}])
    env.replies.extend(
        [
            {
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "c",
                        "name": "terminal_agents",
                        "arguments": json.dumps({"tasks": tasks}),
                    }
                ],
            },
            {"status": "completed", "output_text": "Synthèse"},
        ]
    )
    assert app.execute("/orchestrator Répartis le travail") == "Synthèse"
    payload = json.loads(env.requests[1].content)
    assert "Réponse Question" in payload["input"][-1]["output"]
    assert app.s.usage_total()["requests"] == 3 and len(workers) == 1
    assert {
        "write_file",
        "edit_file",
        "run_shell",
        "delegate",
        "terminal_agents",
    } <= app.toolbox().index.keys()
    assert "terminal_agents" not in app.toolbox("review").index
    assert "terminal_agents" not in app.toolbox(read_only=True).index
    assert "terminal_agents" not in app.toolbox(delegate=False).index
    app.permission = "read"
    assert "terminal_agents" not in app.toolbox().index


def test_orchestrator_more_than_five_repeated_roles(app, env):
    app.execute("/orchestrator")
    env.replies.extend({"status": "completed", "output_text": "Analyse " + str(i)} for i in range(7))
    app.execute("/parallel " + ",".join(["review"] * 7) + " Relis")
    assert len(app.s.child_usage) == 7 and len(env.requests) == 7


def test_more_than_five_distinct_jobs_and_partial_failure(app, env, monkeypatch):
    barrier = threading.Barrier(6)
    monkeypatch.setattr(ta, "terminal_command", lambda: ["fake"])

    def exchange(args, cwd, options, stop):
        child = env.store.get(options["session"])
        if options["task"] == "z":
            raise Problem("indisponible")
        barrier.wait(8)
        child.turns.append({"user": options["task"], "assistant": "Fini"})
        env.store.save(child)
        return {"ok": True}

    monkeypatch.setattr(ta, "_exchange", exchange)
    jobs = [{"agent": "code", "task": x} for x in "abcdefz"]
    results = json.loads(app.execute("/terminal " + json.dumps(jobs)))
    assert len(results) == 7 and len({r["session"] for r in results}) == 7
    assert results[-1]["error"] == "indisponible" and all("answer" in r for r in results[:-1])


def test_rejects_malformed_input_and_preserves_permissions(app, env, monkeypatch):
    monkeypatch.setattr(ta, "_launch", lambda *a: pytest.fail("Lancement inattendu"))
    for text in ("[]", '[{"agent":"review"}]', "review ", env.client.key, '{"task":"X","agent":"inconnu"}'):
        with pytest.raises(Problem):
            ta.parse_tasks(app, text)
    app.permission = "ask"
    with pytest.raises(Problem, match="refusée"):
        app.toolbox().invoke("terminal_agents", {"tasks": "review Essai"}, None)
    assert not env.requests and not app.s.child_usage
