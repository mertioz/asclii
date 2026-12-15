from __future__ import annotations

import io
import json

import pytest
from rich.console import Console

from asclii.application import App
from asclii.common import Problem
from asclii.ui import UI


def call(name, cid, **arguments):
    return {"type": "function_call", "name": name, "call_id": cid, "arguments": json.dumps(arguments)}


def done(*items):
    return {
        "id": "resp_first",
        "status": "completed",
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "output": list(items)
        or [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "ok"}]}],
    }


@pytest.fixture
def app(env, monkeypatch):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), color_system=None))
    monkeypatch.setattr(ui, "confirm", lambda *_: True)
    a = App(env.store, ui, env.s, client=env.client)
    yield a
    a.close()


def test_move_delete_checkpoint_and_restore(env, app):
    file = env.root / "source.md"
    file.write_bytes("été\r\n".encode("utf-8-sig"))
    env.replies.extend(
        [
            done(
                call("read_file", "01", path="source.md", start=1, count=10),
                call("move_file", "02", path="source.md", destination="bac/dest.md"),
            ),
            done(),
            done(
                call("read_file", "03", path="bac/dest.md", start=1, count=10),
                call("delete_file", "04", path="bac/dest.md"),
            ),
            done(),
        ]
    )
    app.execute("/checkpoint initial")
    app.execute("Déplace le fichier")
    target = env.root / "bac" / "dest.md"
    assert target.is_file() and not file.exists()
    assert target.read_bytes() == "été\r\n".encode("utf-8-sig")
    app.execute("Supprime la copie")
    assert not target.exists()
    app.execute("/restore initial")
    assert not target.exists() and file.is_file()
    assert file.read_bytes() == "été\r\n".encode("utf-8-sig")
    assert len(env.s.undone) == 2
    app.execute("/redo")
    assert target.is_file() and not file.exists()
    app.execute("/redo")
    assert not target.exists()


def test_checkpoint_on_conflicting_file(env, app):
    env.replies.extend([done(call("write_file", "01", path="a", content="agent")), done()])
    app.execute("/checkpoint initial")
    app.execute("Écris")
    (env.root / "a").write_text("différent", encoding="utf-8")
    with pytest.raises(Problem, match="Conflit"):
        app.execute("/restore initial")
    assert env.ws.read("a") == "différent"
    assert len(app.s.turns) == 1


def test_local_limit_resume(env, app):
    env.replies.extend(
        [
            done(call("update_plan", "01", progress="1. Lire les fichiers")),
            done(call("list_files", "02", folder=".", pattern="*")),
            done(),
        ]
    )
    app.execute("/budget 1")
    with pytest.raises(Problem, match="Pause"):
        app.execute("Planifie")
    assert env.s.pending["count"] == 1 and env.s.pending["stage"] == "send"
    app.execute("/todos")
    assert "Lire les fichiers" in app.ui.console.file.getvalue()
    app.execute("/budget 5")
    assert app.execute("/continue") == "ok"
    assert len(env.requests) == 3 and env.s.usage["requests"] == 3


def test_cancel_after_background_completion_skips_commands(env, app):
    env.replies.extend(
        [
            {"status": "queued", "id": "resp_A"},
            done(call("write_file", "x", path="never.txt", content="never")),
        ]
    )
    app.execute("/background vérifie")
    app.execute("/cancel")
    assert not env.s.pending and not (env.root / "never.txt").exists()
    assert "Annulé" in env.s.last


def test_uncertain_sending_does_not_repeat(env, app, monkeypatch):
    import httpx

    def failure(req):
        raise httpx.ReadTimeout("too long", request=req)

    env.replies.append(failure)
    with pytest.raises(Problem):
        app.execute("un essai")
    assert env.s.pending["stage"] == "submitting"
    monkeypatch.setattr(app.ui, "confirm", lambda *_: False)
    with pytest.raises(Problem):
        app.execute("/continue")
    assert len(env.requests) == 1
    app.execute("/cancel")
    assert not env.s.pending


def test_lost_shell_result_not_repeated(env, app, monkeypatch):
    count = 0

    def interrupted(*args, **kwargs):
        nonlocal count
        count += 1
        raise KeyboardInterrupt

    monkeypatch.setattr(app.jobs, "start", interrupted)
    env.replies.extend([done(call("run_shell", "321", command="Write-Output ok", timeout=8)), done()])
    with pytest.raises(Problem):
        app.execute("test")
    app.switch_session(env.store.get(env.s.id))
    assert app.execute("/continue") == "ok"
    assert count == 1 and "non répétée" in json.loads(env.requests[1].content)["input"][-1]["output"]


def test_side_usage_persists_in_root(env, app):
    env.replies.extend([done(), done(), done()])
    app.execute("/spawn review vérifie")
    app.execute("/parallel review,plan vérifie")
    assert app.s.usage_total()["requests"] == 3
    assert app.s.usage_total()["input"] == 30
    assert env.store.get(app.s.id).usage_total()["output"] == 15


def test_sandbox_blocks_edits_and_mcp(env, app):
    app.execute("/setup-default-sandbox on")
    assert not app.toolbox().can_write and app.cfg.read_only
    with pytest.raises(Problem):
        app.execute("/init")
    with pytest.raises(Problem):
        app.execute("/shell Write-Output ok")
    app.execute("/setup-default-sandbox off")
    assert app.toolbox().can_write
