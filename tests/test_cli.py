"""Vérification du point d'entrée sans appels réseau ni clé réelle."""

from __future__ import annotations

import io
import json
import sys

import httpx
import pytest

from asclii import main
from asclii.common import ASTRA, Problem


@pytest.fixture
def cli(env, monkeypatch):
    def init(self, key="", organization="", project="", *, transport=None):
        factory(self, key, organization, project, transport=env.client.transport)

    from asclii.provider import OpenAI

    factory = OpenAI.__init__
    monkeypatch.setattr(OpenAI, "__init__", init)
    monkeypatch.setenv("OPENAI_API_KEY", "test-token-0123456789")
    monkeypatch.chdir(env.root)

    def run(*args, stdin=""):
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        return main.run(main.parser().parse_intermixed_args(list(args)))

    return run


def done(text):
    return {
        "id": "resp_first",
        "status": "completed",
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
        ],
    }


def test_cli_json_pipe_and_resumed_session(env, cli, capsys):
    env.replies.extend([done("réponse"), done("suite")])
    assert cli("exec", "--json", "-a", "plan", "--image", "a.md", "-", "-o", "out.txt", stdin="à lire") == 1
    capsys.readouterr()
    (env.root / "a.md").write_text("Bonjour", "utf-8")
    assert cli("exec", "--json", "-a", "plan", "--image", "a.md", "-", "-o", "out.txt", stdin="à lire") == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert events[-1]["type"] == "done"
    assert events[-2] == {"type": "answer", "text": "réponse"}
    assert (env.root / "out.txt").read_text("utf-8") == "réponse"
    req = json.loads(env.requests[0].content)
    assert req["input"][0]["role"] == "developer"
    assert req["input"][-1]["content"][0]["text"] == "à lire"
    assert "write_file" not in str(req["tools"])
    assert cli("exec", "resume", "--last", "--quiet", "suite") == 0
    assert capsys.readouterr().out.strip() == "suite"
    assert len(env.store.get(events[-1]["session"]).turns) == 2
    assert cli("exec", "-o", "out.txt", "rien") == 1
    assert len(env.requests) == 2


def test_cli_models_and_doctor(env, cli, capsys):
    env.replies.extend([{"data": [{"id": "test-model"}]}, {"data": [{"id": ASTRA}]}])
    assert cli("models", "--json") == 0
    assert "test-model" in capsys.readouterr().out
    assert cli("doctor", "--online") == 0
    assert "visible" in capsys.readouterr().out
    assert cli("--list-commands", "--json") == 0
    assert json.loads(capsys.readouterr().out)["type"] == "commands"


def test_cli_persistent_and_detached_resume(env, cli, capsys):
    env.replies.extend([{"id": "resp_TEST", "status": "queued"}, done("fini")])
    assert cli("exec", "--persistent", "--background", "--json", "longue demande") == 0
    emitted = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert emitted[-1]["type"] == "detached"
    key = emitted[-1]["session"]
    assert cli("exec", "resume", key, "--json") == 0
    assert env.requests[1].method == "GET"
    assert env.store.get(key).last == "fini"
    assert cli("resume", "--last") == 0


def test_cli_bad_flags(cli):
    for flags in (
        ["--unknown"],
        ["--provider", "bad"],
        ["--persistent", "--effort", "high"],
        ["--persistent", "--model", "luna"],
        ["--json", "--quiet"],
        ["--with-api-key"],
    ):
        with pytest.raises(Problem):
            cli(*flags)


def test_cli_piped_session(cli, capsys):
    assert cli("--plain", stdin="/agent\n/model astra\n/variant max\n/persistent on\n/status\n/q\n") == 0
    result = capsys.readouterr().out
    assert "Persistent" in result and "orchestrator" in result
    assert cli(stdin="/wrongcommand\n") == 1
    assert "inconnue" in capsys.readouterr().out


def test_cli_no_auth_or_bad_key(cli, env, capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    assert cli("exec", "--json", "bonjour") == 1
    assert json.loads(capsys.readouterr().out)["type"] == "error"
    env.replies.append(httpx.Response(401, json={"error": {"message": "unauthorized"}}))
    assert cli("login", "--with-api-key", stdin="fake-token-for-login\n") == 1
    assert not env.store.vault.path.exists()
    assert "fake-token-for-login" not in capsys.readouterr().out


def test_cli_explicit_key_pipe(cli, env, monkeypatch, capsys):
    if sys.platform != "win32":
        pytest.skip("Windows")
    monkeypatch.delenv("OPENAI_API_KEY")
    env.replies.extend([{"data": [{"id": ASTRA}]}, done("OK")])
    assert cli("login", "--with-api-key", stdin="abc123456789xyz\n") == 0
    assert cli("exec", "--model", "astra", "--effort", "max", "--read-only", "Une réponse") == 0
    assert env.requests[1].headers["Authorization"] == "Bearer abc123456789xyz"
    assert "abc123456789xyz" not in capsys.readouterr().out
    assert cli("logout") == 0
    assert not env.store.vault.path.exists()


def test_eco_cli_and_cost_preview(cli, env, capsys):
    env.replies.append(done("ok"))
    assert (
        cli(
            "exec",
            "--eco",
            "--budget-usd",
            "0.20",
            "--max-output-tokens",
            "4096",
            "--max-steps",
            "5",
            "--json",
            "Analyse le projet",
        )
        == 0
    )
    body = json.loads(env.requests[0].content)
    assert body["service_tier"] == "default" and body["reasoning"]["effort"] == "low"
    assert body["model"] == ASTRA and body["max_output_tokens"] == 4096
    capsys.readouterr()
    assert cli("usage", "--last", "--json") == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    stats = next(row for row in events if row["type"] == "meter")
    assert stats["estimate_usd"] == 0.00028
    assert cli("context", "explication") == 0
    assert len(env.requests) == 1


def test_window_cli(cli, env):
    env.replies.append({"id": "resp_delayed", "status": "queued"})
    assert cli("exec", "--window", "8h", "--background", "--json", "Relis le code") == 0
    request = json.loads(env.requests[0].content)
    assert request["background_options"]["completion_window"] == "8h"
    assert request["service_tier"] == "default" and request["background"]
    assert not request.get("stream")
    assert len(env.requests) == 1


def test_run_flags_never_saved_when_changing_theme(cli, env):
    assert cli("--eco", "--max-steps", "2", "--max-output-tokens", "2048", "/theme velours") == 0
    data = json.loads((env.home / "config.json").read_text("utf8"))
    assert data["theme"] == "velours"
    assert data["optimization"] == "balanced" and "max_steps" not in data and data["max_output_tokens"] == 0
    assert cli("eco", "on") == 0
    assert json.loads((env.home / "config.json").read_text("utf8"))["optimization"] == "eco"


def test_permission_saved_and_flags_only_override_one_launch(env, cli, capsys):
    from asclii.state import Settings

    Settings(permission="full").save(env.home)
    for args, expected in [
        ((), "full"),
        (("--read-only",), "read"),
        (("--permissions", "ask"), "ask"),
        (("--permission", "auto"), "auto"),
        ((), "full"),
    ]:
        assert cli(*args, "permission", "status") == 0
        assert "Mode actuel · " + expected in capsys.readouterr().out
        assert Settings.load(env.home).permission == "full"
    assert cli("/permission", "auto") == 0
    assert Settings.load(env.home).permission == "auto"
    assert cli("/permission", "full") == 0
    assert Settings.load(env.home).permission == "auto"


def test_step_limit_opt_out(cli, env, capsys):
    from asclii.state import Settings

    assert cli("/budget", "10") == 0
    assert cli("--max-steps", "0", "/budget") == 0
    assert "aucune" in capsys.readouterr().out
    assert Settings.load(env.home).max_steps == 10
    assert cli("/budget", "0") == 0
    assert Settings.load(env.home).max_steps == 0
