"""Contrats locaux du choix partagé, des outils et des limites de rôle."""

import io
import json
from types import SimpleNamespace

import pytest
from rich.console import Console

from asclii.application import App
from asclii.commands import load_commands
from asclii.common import Problem
from asclii.permissions import MODES, ApprovalExpired
from asclii.state import Session, Settings, Store
from asclii.tools import Denied
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), color_system=None))
    app = App(env.store, ui, env.s, client=env.client)
    yield app
    app.close()


def test_single_picker_and_persistent_choice(env, app, monkeypatch):
    reg = load_commands()
    assert "permission" in reg.commands and "permissions" not in reg.lookup
    monkeypatch.setattr(app.ui, "interactive", True)
    monkeypatch.setattr(app.ui, "pick", lambda title, rows, selected: "full")
    monkeypatch.setattr(app.ui, "confirm", lambda text: False)
    app.execute("/permission")
    assert app.permission == "ask" and Settings.load(env.home).permission == "ask"
    monkeypatch.setattr(app.ui, "confirm", lambda text: True)
    app.execute("/permission")
    assert app.permission == "full" and Settings.load(env.home).permission == "full"
    other = App(Store(env.home), app.ui, Session(str(env.root)))
    assert other.permission == "full"
    other.execute("/permission auto")
    app.execute("/permission status")
    assert app.permission == "auto"
    assert Settings.load(env.home).permission == "auto"
    other.close()


def test_old_settings_fail_closed(env):
    path = env.home / "config.json"
    path.write_text('{"read_only": true}')
    assert Settings.load(env.home).permission == "read"
    path.write_text('{"permission":"unknown"}')
    with pytest.raises(Problem):
        Settings.load(env.home)


def test_two_writers_preserve_selection_and_permission(env):
    one = Settings.load(env.home)
    two = Settings.load(env.home)
    one.permission = "full"
    one.model = "deepseek-flash"
    one.effort = "max"
    one.save(env.home)
    two.theme = "braise"
    two.save(env.home)
    current = Settings.load(env.home)
    assert (current.theme, current.permission, current.selection) == (
        "braise",
        "full",
        ("deepseek-flash", "max", False),
    )
    current.permission = "ask"
    current.save(env.home)
    one.raw = True
    one.save(env.home)
    assert Settings.load(env.home).permission == "ask"


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("kind", ["file", "shell", "remove", "mcp", "delegate"])
def test_tool_approval_matrix(env, monkeypatch, mode, kind):
    env.box.permission = mode
    prompts = []
    monkeypatch.setattr(env.ui, "confirm", lambda text: prompts.append(text) or False)
    automatic = mode == "full" or mode == "auto" and kind == "file"
    if automatic:
        env.box.authorize(kind, "action")
    else:
        with pytest.raises(Denied):
            env.box.authorize(kind, "action")
    assert len(prompts) == int(not automatic and mode != "read")


def test_auto_edits_asks_to_move_delete_and_run(env, app, monkeypatch):
    app.execute("/permission auto")
    prompts = []
    monkeypatch.setattr(app.ui, "confirm", lambda text: prompts.append(text) or False)
    box = app.toolbox()

    def commit(change):
        env.ws.apply(change if isinstance(change, list) else [change])

    box.invoke("write_file", {"path": "note", "content": "un"}, commit)
    box.invoke(
        "edit_file", {"path": "note", "old_text": "un", "new_text": "deux", "replace_all": False}, commit
    )
    assert not prompts and env.ws.read("note") == "deux"
    for name, args in [
        ("delete_file", {"path": "note"}),
        ("move_file", {"path": "note", "destination": "deplace"}),
        ("run_shell", {"command": "echo bonjour", "timeout": 5}),
        ("start_process", {"command": "echo bonjour", "timeout": 5}),
    ]:
        with pytest.raises(Denied):
            box.invoke(name, args, commit)
    app.execute("/shell echo bonjour")
    app.execute("!echo bonjour")
    app.execute("/bg echo bonjour")
    assert len(prompts) == 7 and env.ws.read("note") == "deux"


def test_full_authorizes_tools_and_direct_commands(env, app, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda text: True)
    app.execute("/permission full")
    monkeypatch.setattr(app.ui, "confirm", lambda text: pytest.fail(text))
    app.cfg.mcp["demo"] = {"argv": ["mock"]}
    app.servers["demo"] = SimpleNamespace(call=lambda name, args: "ok", close=lambda: None)
    assert "ok" in app.toolbox().invoke(
        "mcp_call", {"server": "demo", "tool": "test", "arguments": "{}"}, None
    )
    app.execute("/mcp call demo test {}")
    app.cfg.hooks["before"] = {"enabled": True, "command": "echo hook"}
    app.run_hook("before")
    assert "bonjour" in app.execute("!echo bonjour")
    box = app.toolbox()

    def commit(change):
        env.ws.apply(change if isinstance(change, list) else [change])

    box.invoke("write_file", {"path": "a", "content": "un"}, commit)
    box.invoke("move_file", {"path": "a", "destination": "b"}, commit)
    box.invoke("delete_file", {"path": "b"}, commit)
    assert not (env.root / "b").exists()
    assert not app.toolbox("plan").can_write
    with pytest.raises(Problem):
        box.invoke("write_file", {"path": "../hors-projet", "content": "x"}, commit)
    app.execute("/permission ask")
    assert Settings.load(env.home).permission == "ask"


def test_unanswered_approval_can_resume_without_repeating_tool(env, app, monkeypatch):
    app.execute("/permission auto")

    def expired(_):
        raise ApprovalExpired()

    monkeypatch.setattr(app.ui, "confirm", expired)

    def call(name, index, **kw):
        return {"type": "function_call", "call_id": str(index), "name": name, "arguments": json.dumps(kw)}

    env.replies.extend(
        [
            {
                "status": "completed",
                "output": [
                    call("write_file", 1, path="test", content="première étape"),
                    call("delete_file", 2, path="test"),
                ],
            },
            {"status": "completed", "output_text": "terminé"},
        ]
    )
    with pytest.raises(Problem, match="expirée"):
        app.ask("Traite le fichier test")
    saved = env.store.get(app.s.id)
    assert saved.pending["index"] == 1 and "inflight" not in saved.pending
    assert env.ws.read("test") == "première étape"
    app.switch_session(saved)
    monkeypatch.setattr(app.ui, "confirm", lambda _: True)
    assert app.execute("/continue") == "terminé"
    assert len(saved.turns[-1]["changes"]) == 2 and not saved.pending


def test_full_multi_step_reaches_end_after_budget_resume(env, app, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda text: True)
    app.execute("/permission full")
    app.execute("/budget 5")
    monkeypatch.setattr(app.ui, "confirm", lambda _: pytest.fail("Confirmation en mode full"))
    for i in range(13):
        env.replies.append(
            {
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "call_id": str(i),
                        "name": "write_file",
                        "arguments": json.dumps({"path": f"etape-{i}.txt", "content": f"résultat {i}"}),
                    }
                ],
            }
        )
    env.replies.append({"status": "completed", "output_text": "13 étapes terminées"})
    with pytest.raises(Problem, match="Pause après 5"):
        app.ask("Effectue les treize étapes.")
    assert len(env.requests) == 5
    with pytest.raises(Problem, match="Pause après 5"):
        app.execute("/continue")
    assert len(env.requests) == 10
    assert app.execute("/continue") == "13 étapes terminées"
    saved = env.store.get(app.s.id)
    assert not saved.pending and len(saved.turns) == 1
    assert len(saved.turns[0]["changes"]) == 13 and len(env.requests) == 14
    assert all(env.ws.read(f"etape-{i}.txt") == f"résultat {i}" for i in range(13))
