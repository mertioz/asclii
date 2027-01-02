from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from prompt_toolkit.document import Document
from rich.console import Console

from asclii.application import App
from asclii.commands import load_commands
from asclii.common import ASTRA, Problem
from asclii.context import import_messages
from asclii.editor import Suggestions
from asclii.state import Settings
from asclii.ui import UI, logo


def complete(text="OK"):
    return {
        "id": "resp_first",
        "status": "completed",
        "usage": {"input_tokens": 8, "output_tokens": 5},
        "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
        ],
    }


@pytest.fixture
def app(env):
    buf = io.StringIO()
    ui = UI(env.store.config, interactive=False, console=Console(file=buf, width=120, color_system=None))
    client = App(env.store, ui, env.s, client=env.client)
    client.buffer = buf
    yield client
    client.close()


def test_command_inventory():
    expected = json.loads(Path(__file__).with_name("slash_reference.json").read_text())
    registry = load_commands()
    assert sorted(registry.commands) == expected["commands"]
    assert {k: v.name for k, v in registry.lookup.items() if k != v.name} == expected["aliases"]
    assert all(c.help and callable(c.fn) for c in registry.commands.values())


def test_register_all_help(app):
    app.execute("/help")
    text = app.buffer.getvalue()
    for cmd in app.registry.commands:
        assert "/" + cmd in text
    for cmd in app.registry.lookup:
        app.execute("/help " + cmd)
    with pytest.raises(Problem, match="Essaie /model"):
        app.execute("/modle")


def test_autocomplete(app):
    suggestions = Suggestions(app)
    assert next(suggestions.get_completions(Document("/mo"), None)).text == "/model"
    assert (
        any(c.text == "persistent" for c in suggestions.get_completions(Document("/pers"), None)) is False
    )
    assert any(c.text == "/persistent" for c in suggestions.get_completions(Document("/pers"), None))
    (app.ws.root / "notes de test.md").write_text("exemple")
    assert next(suggestions.get_completions(Document("Lis @not"), None)).text == '"notes de test.md"'
    assert list(suggestions.get_completions(Document("/connect sk-fake"), None)) == []


def test_subcommands_are_completed_and_recalled(app):
    suggestions = Suggestions(app)
    assert any(c.text == "note" for c in suggestions.get_completions(Document("/assess "), None))
    assert any(c.text == "sbom" for c in suggestions.get_completions(Document("/cyber sb"), None))
    assert any(c.text == "list" for c in suggestions.get_completions(Document("/keys "), None))
    assert app.registry.verbs("inconnue") == []
    # Chaque commande documentée propose ses mots-clés en autocomplétion.
    skipped = {"help", "export", "config", "new"}
    for name, item in app.registry.commands.items():
        if not item.detail or name in skipped or item.aliases:
            continue
        words = app.registry.verbs(name)
        if not words:
            continue
        offered = {c.text for c in suggestions.get_completions(Document("/" + name + " "), None)}
        missing = [
            w
            for w in words
            if w not in offered
            and w
            not in offered
            | {c.text for c in suggestions.get_completions(Document("/" + name + " " + w[:2]), None)}
        ]
        assert not missing, (name, missing)
    # Chaque commande documentée rappelle ses sous-commandes après son exécution.
    for name, item in app.registry.commands.items():
        if not item.detail:
            continue
        app.buffer.seek(0)
        app.buffer.truncate()
        app.execute("/help " + name)
        assert item.detail[0][1] in app.buffer.getvalue(), name


def test_commands_local_workflow(app, env):
    for line in (
        "/doctor",
        "/doctor",
        "/profile",
        "/permission",
        "/pwd",
        "/context",
        "/usage",
        "/status",
        "/themes",
        "/ide README.md",
    ):
        if line.startswith("/ide"):
            (env.root / "README.md").write_text("mon projet", encoding="utf-8")
        app.execute(line)
    assert app.attachments[0]["name"] == "README.md"
    for line in (
        "/drop",
        "/theme braise",
        "/pet bot",
        "/timestamps on",
        "/tui ascii",
        "/config max_steps 12",
        "/keymap model f2",
        "/title {model} {project}",
        "/statusline agent tokens",
        "/raw on",
        "/vim on",
        "/privacy on",
        "/memory add Mon test",
        "/presets add bilan /status",
        "/bilan",
        "/hooks add before Write-Output OK",
        "/reload",
        "/config reasoning_summary on",
        "/config",
        "/model sol high",
        "/fast on",
        "/agent debug",
        "/rename Discussion test",
        "/init",
        "/search conventions",
        "/read AGENTS.md",
        "/files",
        "/warnings",
        "/git",
    ):
        if line == "/git":
            with pytest.raises(Problem):
                app.execute(line)
        else:
            app.execute(line)
    assert app.s.model == "gpt-6.2-sol" and app.s.effort == "high" and app.s.fast
    assert app.s.agent == "debug" and not app.attachments
    assert (env.root / "AGENTS.md").exists()
    assert env.store.get(app.s.id).name == "Discussion test"
    assert "conventions" in app.buffer.getvalue()
    cfg = Settings.load(env.home)
    assert cfg.theme == "braise" and cfg.keymap["model"] == "f2" and cfg.raw and cfg.vim and cfg.privacy
    assert not cfg.hooks["before"]["enabled"]
    assert cfg.max_steps == 12 and not env.requests


def test_model_catalog_change_and_options(app, env):
    env.replies.extend(
        [{"data": [{"id": "ft:next:company:abc"}, {"id": ASTRA}, {"id": "omni-moderation-latest"}]}]
    )
    app.execute("/models")
    assert "ft:next:company:abc" in app.buffer.getvalue()
    for line in ("/model GPT 6.3 Astra", "/variant max", "/persistent on", "/persistent status"):
        app.execute(line)
    assert app.s.persistent and app.s.effort == "max"
    app.execute("/models luna")
    assert not app.s.persistent and app.s.model == "gpt-6-luna"
    with pytest.raises(Problem):
        app.execute("/persistent on")
    app.execute("/model astra persistent")
    app.execute("/effort high")
    assert app.s.effort == "high" and not app.s.persistent
    app.execute("/teams org-test proj_X")
    assert app.client.project == "proj_X"
    app.execute("/teams reset")
    with pytest.raises(Problem):
        app.execute("/connect sk-xx-do-not-enter-in-arguments")
    app.execute("/logout")
    assert not app.client.key


def test_connect_validate_and_logout(app, env, monkeypatch):
    fake = "fictitious_abcdefghijklmnop"
    monkeypatch.setattr(app.ui, "ask", lambda *args, **kwargs: fake)
    env.replies.append({"data": [{"id": ASTRA}]})
    app.execute("/connect")
    assert app.client.key == fake
    assert fake not in app.buffer.getvalue()
    assert env.requests[0].method == "GET"
    app.execute("/logout")
    assert not env.store.vault.path.exists()


def test_interactive_flow_with_file_and_undo(app, env, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda *args: True)
    (env.root / "a.md").write_text("hello", encoding="utf-8")
    (env.root / "AGENTS.md").write_text("Teste la sortie", encoding="utf-8")
    env.replies.extend(
        [
            {
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "name": "write_file",
                        "call_id": "c_1",
                        "arguments": json.dumps({"path": "note.md", "content": "Voilà"}),
                    }
                ],
            },
            complete("Tout bon"),
            complete("Vérifié"),
        ]
    )
    app.execute("/memory add format court")
    app.execute("/mention a.md")
    app.execute("Crée la note @a.md")
    body = json.loads(env.requests[0].content)
    developer = body["input"][0]
    assert developer["role"] == "developer" and "instructions" not in body
    assert "Teste la sortie" in developer["content"] and "format court" in developer["content"]
    assert len(body["input"][-1]["content"]) == 2 and not app.attachments
    assert app.s.last == "Tout bon"
    app.execute("/diff turn")
    app.execute("/undo")
    assert not env.ws.path("note.md").exists() and len(app.s.turns) == 0
    app.execute("/redo")
    assert env.ws.read("note.md") == "Voilà"
    app.execute("/plan Effectue une revue")
    body = json.loads(env.requests[-1].content)
    assert not any(t["name"] == "write_file" for t in body["tools"])
    assert body["input"][1]["role"] == "user" and body["input"][2]["content"].startswith("Tout bon")
    app.execute("/timeline 2")
    app.execute("/recap")
    app.execute("/compact")
    assert app.s.compacted == 2 and "Vérifié" in app.s.summary
    app.execute("/undo")
    assert not app.s.summary
    assert len(app.s.turns) == 1


def test_denial_once_then_explicit_approval(app, env, monkeypatch):
    env.replies.extend(
        [
            {
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "name": "write_file",
                        "call_id": "c_1",
                        "arguments": json.dumps({"path": "note.md", "content": "autorisée"}),
                    }
                ],
            },
            complete("Refusé"),
        ]
    )
    app.execute("Écris")
    assert not (env.root / "note.md").exists()
    assert app.last_denied
    monkeypatch.setattr(app.ui, "confirm", lambda *_: True)
    app.execute("/approve")
    assert (env.root / "note.md").is_file()
    with pytest.raises(Problem):
        app.execute("/approve")


def test_agents_and_forks(app, env):
    env.replies.extend(
        [complete("racine"), complete("à part"), complete("avis 1"), complete("avis 2"), complete("avis 3")]
    )
    app.execute("première question")
    parent = app.s
    answer = app.execute("/side question de côté")
    assert answer == "à part" and len(parent.turns) == 1
    assert app.execute("/spawn explore teste") == "avis 1"
    result = app.execute("/parallel plan,review vérifie cette demande")
    assert "avis 2" in result and "avis 3" in result
    assert len(parent.turns) == 2
    assert all(
        "write_file" not in [f.get("name") for f in json.loads(r.content)["tools"]]
        for r in env.requests[1:]
    )
    assert len([s for s in env.store.recent() if s.parent == parent.id]) == 4
    app.execute("/fork 1")
    assert app.s.id != parent.id and len(app.s.turns) == 1 and app.s.parent == parent.id
    app.execute("/archive")
    assert len(env.store.recent(archived=True)) == 1
    app.execute("/resume " + parent.short)
    assert app.s.id == parent.id


def test_share_and_import_export(app, env, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda question: True)
    env.replies.append(complete("<script>alert(1)</script>"))
    app.execute("salut")
    app.execute("/share")
    path = next((env.home / "shares").glob("*.html"))
    assert "<script>" not in path.read_text("utf-8")
    app.execute("/unshare")
    assert not path.exists()
    app.execute("/export test.json")
    app.execute("/export test.md")
    assert "salut" in env.ws.read("test.md")
    original = app.s
    app.execute("/import test.json")
    assert app.s.last == original.last and app.s.id != original.id
    assert "changes" not in env.ws.read("test.json")


@pytest.mark.parametrize("kind", ["codex", "claude"])
def test_import_excludes_tools(tmp_path, kind):
    if kind == "codex":
        lines = [
            {"type": "event_msg", "payload": {"type": "user_message", "message": "hi"}},
            {"type": "response_item", "payload": {"type": "function_call", "arguments": "private"}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "hello"}},
        ]
    else:
        lines = [
            {"type": "user", "message": {"content": "hi"}},
            {
                "type": "assistant",
                "message": {
                    "content": [{"type": "tool_use", "text": "private"}, {"type": "text", "text": "hello"}]
                },
            },
        ]
    path = tmp_path / "test.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines), encoding="utf-8")
    turns = import_messages(path, kind)
    assert turns[0]["assistant"] == "hello" and turns[0]["user"] == "hi" and "private" not in str(turns)


def test_custom_extensions(app, env):
    for name, value in (
        ("skills/demo/SKILL.md", "Sois clair"),
        ("agents/local.md", "Rôle local"),
        ("commands/build-doc.md", "Explique $ARGUMENTS"),
    ):
        path = env.root / ".asclii" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
    p = env.home / "plugins" / "documentation" / "commands" / "howto.md"
    p.parent.mkdir(parents=True)
    p.write_text("Comment faire", encoding="utf-8")
    app.execute("/reload")
    app.execute("/plugins enable documentation")
    assert "howto" in app.ext.commands
    app.execute("/agent local")
    assert not app.toolbox().can_write
    app.execute("/skills demo")
    env.replies.append(complete())
    app.execute("/build-doc python")
    req = json.loads(env.requests[0].content)
    assert req["input"][-1]["content"][0]["text"] == "Explique python"
    assert "Sois clair" in str(req)
    assert req["input"][0]["role"] == "developer" and "Rôle local" in req["input"][0]["content"]


def test_background_and_cancel(app, env):
    env.replies.extend([{"status": "in_progress", "id": "resp_a"}, {"status": "cancelled"}])
    app.execute("/background Salut")
    assert app.s.pending["rid"] == "resp_a"
    with pytest.raises(Problem):
        app.execute("/model sol")
    app.execute("/cancel")
    assert not app.s.pending
    assert env.requests[-1].url.path.endswith("/cancel")


def test_feedback_contains_no_sensitive_details(app, env):
    app.execute("/feedback vérification")
    with zipfile.ZipFile(next(env.root.glob("*.zip"))) as z:
        content = z.read("diagnostic.txt").decode()
        assert env.client.key not in content and str(env.home) not in content
        assert z.read("commentaire.txt").decode() == "vérification"


def test_goal_and_web(app, env):
    env.replies.extend([complete(), complete(), complete()])
    app.execute("/goal évaluer la documentation")
    assert app.s.goal_status == "active"
    app.execute("/goal pause")
    assert app.s.goal_status == "paused"
    app.execute("/goal resume")
    assert "évaluer la documentation" in json.loads(env.requests[-1].content)["input"][0]["content"]
    app.execute("/goal done")
    app.execute("/web utilise des références")
    assert {"type": "web_search"} in json.loads(env.requests[-1].content)["tools"]


def test_palette_and_small_windows():
    for width in (20, 44, 55, 80, 140):
        assert max(len(line) for line in logo(width=width).plain.splitlines()) <= width
    for width in (20, 45, 80, 110):
        assert "ASCLII" not in logo(width=width).plain
        assert "█████" not in logo(width=width).plain
