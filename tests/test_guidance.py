"""Précisions dans un tour en cours. Aucun accès réseau."""

import json
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from prompt_toolkit.buffer import Buffer

from asclii.application import App
from asclii.common import Problem
from asclii.screen import Request, Screen
from asclii.state import Store
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False)
    app = App(env.store, ui, env.s, permission="auto", client=env.client)
    board = Screen(app)
    board.buffer = Buffer(on_text_changed=board._changed)
    board.app = SimpleNamespace(
        vi_state=SimpleNamespace(reset=lambda: None), invalidate=lambda: None, is_running=False
    )
    ui.screen = board
    yield app
    ui.screen = None
    app.close()


def send(app, text):
    board = app.ui.screen
    assert board.steering
    board.buffer.insert_text(text)
    board._accept()
    assert not board.buffer.text


def done(text="Terminé", *calls):
    return {
        "id": "resp_done",
        "status": "completed",
        "usage": {"input_tokens": 11, "output_tokens": 5},
        "output_text": text,
        "output": list(calls),
    }


def write(name):
    return {
        "type": "function_call",
        "call_id": name,
        "name": "write_file",
        "arguments": json.dumps({"path": name, "content": "ok"}),
    }


def body(env, i=-1):
    return json.loads(env.requests[i].content)


def test_during_stream_same_turn_keeps_context_and_discards_stale_tools(app, env):
    token = []

    def stream(_):
        token.append(app.ui.screen.inbox)
        send(app, "Ne crée plus de fichier.")
        send(app, "Explique en français.")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='data: {"type":"response.output_text.delta","delta":"brouillon"}\n\n'
            + "data: "
            + json.dumps({"type": "response.completed", "response": done("", write("ancien"))})
            + "\n\n",
        )

    env.replies.extend([done("", write("déjà-fait")), stream, done("Modifié")])
    assert app.ask("Commence") == "Modifié"
    p = body(env)["input"]
    assert "déjà-fait" in p[-3]["output"]
    assert p[-2:] == [
        {"role": "user", "content": t} for t in ["Ne crée plus de fichier.", "Explique en français."]
    ]
    assert (env.root / "déjà-fait").exists() and not (env.root / "ancien").exists()
    session = env.store.get(app.s.id)
    assert not session.pending and len(session.turns) == 1
    assert len(session.turns[0]["changes"]) == 1
    assert "Explique en français." in session.turns[0]["user"]
    assert session.usage["requests"] == 3 and session.usage["missing_usage"] == 1
    assert not app.ui.screen.steering and not env.store.submit_guidance(token[0], "trop tard")


def test_during_multi_tool_batch_skips_unstarted_calls(app, env, monkeypatch):
    apply = app.ws.apply

    def intercept(changes):
        apply(changes)
        send(app, "Arrête les écritures.")

    monkeypatch.setattr(app.ws, "apply", intercept)
    env.replies.extend([done("", write("un"), write("deux")), done()])
    assert app.ask("Crée deux fichiers") == "Terminé"
    assert (env.root / "un").is_file() and not (env.root / "deux").exists()
    before, skipped, extra = body(env)["input"][-3:]
    assert before["call_id"] == "un" and skipped["call_id"] == "deux" and "Non exécuté" in skipped["output"]
    assert extra["content"] == "Arrête les écritures."
    assert len(env.requests) == 2


def test_at_final_commit_and_budget_resume(app, env, monkeypatch):
    original = env.store.close_guidance

    def late(p):
        monkeypatch.setattr(env.store, "close_guidance", original)
        send(app, "Donne aussi un exemple.")
        return original(p)

    monkeypatch.setattr(env.store, "close_guidance", late)
    app.cfg.max_steps = 1
    env.replies.extend([done("Ancienne réponse"), done("Avec exemple")])
    with pytest.raises(Problem, match="Pause après 1"):
        app.ask("Explique")
    app.switch_session(env.store.get(app.s.id))
    assert app.execute("/continue") == "Avec exemple"
    assert str(body(env)["input"]).count("Donne aussi un exemple.") == 1
    assert len(app.s.turns) == 1 and app.s.usage["requests"] == 2


def test_concurrent_chat_replaces_stale_final_response(app, env):
    app.execute("/model gpt-audio-mini")
    ready = threading.Event()
    release = threading.Event()

    def blocked(_):
        ready.set()
        assert release.wait(5)
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "Ancienne"}}]}
        )

    env.replies.extend([blocked, {"choices": [{"message": {"role": "assistant", "content": "Nouvelle"}}]}])
    answers = []
    thread = threading.Thread(target=lambda: answers.append(app.ask("Question")))
    thread.start()
    try:
        assert ready.wait(5)
        send(app, "Et les tests ?")
    finally:
        release.set()
        thread.join(5)
    assert answers == ["Nouvelle"]
    assert body(env)["messages"][-1] == {"role": "user", "content": "Et les tests ?"}


def test_pending_remote_waits_for_confirmed_cancellation(app, env):
    app.s.persistent = True

    def accepted(_):
        send(app, "Corrige la couleur")
        return httpx.Response(200, json={"id": "resp_busy", "status": "queued"})

    env.replies.extend([accepted, {"id": "resp_busy", "status": "cancelled"}, done()])
    assert app.ask("Dessine") == "Terminé"
    assert env.requests[1].url.path.endswith("/responses/resp_busy/cancel")
    assert body(env)["input"][-1]["content"] == "Corrige la couleur"
    assert body(env)["background"] and len(env.requests) == 3


def test_continuous_wait_wakes_and_review_restored(app, env):
    app.execute("/model sol")
    wait = {"type": "function_call", "call_id": "w", "name": "wait", "arguments": '{"seconds":180}'}
    env.replies.extend([done("", wait), done("nouveau bilan"), done("CONTINU_OK\nBilan vérifié")])
    answers = []
    thread = threading.Thread(target=lambda: answers.append(app.execute("/continu Garde le suivi")))
    thread.start()
    stop = time.monotonic() + 5
    while not app.s.pending.get("continu", {}).get("wake") and time.monotonic() < stop:
        time.sleep(0.01)
    assert app.s.pending["continu"]["wake"]
    other = Store(env.home)
    assert other.submit_guidance(app.ui.screen.inbox, "Termine maintenant")
    thread.join(4)
    assert answers == ["Bilan vérifié"]
    assert body(env, 1)["input"][-1]["content"] == "Termine maintenant"
    assert app.s.turns[-1]["continu"]["phase"] == "done"


def test_draft_survives_approval_and_normal_end(app):
    board = app.ui.screen
    board.inbox = "live"
    board.buffer.insert_text("mon brouillon")
    board._open(Request("confirm", "Approuver ?"))
    assert not board.buffer.text and not board.steering
    board.buffer.insert_text("oui")
    board.finish("oui")
    assert board.buffer.text == "mon brouillon"
    board.inbox = None
    board._open(Request("read"))
    assert board.buffer.text == "mon brouillon"


def test_late_message_and_secret_preserved_in_input_not_sent(app, env):
    board = app.ui.screen
    board.inbox = "closed"
    for text in (env.client.key, "message tardif"):
        board.buffer.text = text
        board._accept()
        assert board.buffer.text == text
    assert not env.requests


def test_continuous_attached_worker_gets_new_message(app, env, monkeypatch):
    import subprocess

    original = subprocess.Popen
    snippet = """
import time
from asclii.provider import OpenAI
def local(self, body, delta):
    last=body['input'][-1].get('content','')
    if last=='Mission':
        time.sleep(0.7)
        return {'status':'completed','output_text':'réponse dépassée'}
    if last=='Change de couleur':
        return {'status':'completed','output_text':'correction effectuée'}
    assert any(item.get('content')=='Change de couleur' for item in body['input'])
    return {'status':'completed','output_text':'CONTINU_OK\\nTravail adapté'}
OpenAI.response=local
"""

    def spawn(args, *pos, **kw):
        if args[-1] == "--continu-worker":
            args = args.copy()
            args[args.index("-c") + 1] = args[args.index("-c") + 1].replace(
                "from asclii.main import main;", "\n" + snippet + "\nfrom asclii.main import main;"
            )
        return original(args, *pos, **kw)

    monkeypatch.setattr(subprocess, "Popen", spawn)
    app.execute("/model sol")
    app.client.transport = None
    app.worker_enabled = True

    def on_work(*args, **kwargs):
        monkeypatch.setattr(app.ui, "busy", original_busy)
        send(app, "Change de couleur")

    original_busy = app.ui.busy
    monkeypatch.setattr(app.ui, "busy", on_work)
    assert app.execute("/continu Mission") == "Travail adapté" and not app.s.pending
    assert "Change de couleur" in app.s.turns[-1]["user"]
    assert app.s.usage["requests"] == 3


def test_budgeted_request_keeps_usage_before_followup(app, env):
    app.execute("/budget tokens 500")

    def reply(_):
        send(app, "Suite")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='data: {"type":"response.output_text.delta","delta":"avant"}\n\n'
            + "data: "
            + json.dumps({"type": "response.completed", "response": done("", write("périmé"))})
            + "\n\n",
        )

    env.replies.extend([reply, done()])
    assert app.ask("Question") == "Terminé"
    assert not (env.root / "périmé").exists()
    assert app.s.usage["input"] == 22 and app.s.usage["requests"] == 2
    assert body(env)["input"][-1]["content"] == "Suite"


def test_update_arriving_before_authorization_prevents_action(app, env, monkeypatch):
    app.permission = "ask"

    def confirm(_):
        send(app, "Ne crée rien")
        return True

    monkeypatch.setattr(app.ui, "confirm", confirm)
    env.replies.extend([done("", write("périmé")), done()])
    assert app.ask("Crée le fichier") == "Terminé"
    assert not (env.root / "périmé").exists()
    assert "non exécutée" in body(env)["input"][-2]["output"]
    assert body(env)["input"][-1]["content"] == "Ne crée rien"


def test_plugin_keeps_draft_when_user_changes_instructions(app, env):
    def late(_):
        send(app, "Ajoute /saluer")
        return httpx.Response(200, json=done("Périmé"))

    env.replies.extend(
        [
            done("", write("notes.md")),
            late,
            done(
                "",
                write("commands/saluer.md"),
                {
                    "type": "function_call",
                    "name": "install_plugin",
                    "call_id": "publish",
                    "arguments": json.dumps({"name": "bonjour"}),
                },
            ),
            done(),
        ]
    )
    assert app.execute("/plugins add mon-plugin") == "Terminé"
    target = env.home / "plugins/bonjour"
    assert (target / "notes.md").exists() and (target / "commands/saluer.md").exists()
    assert not list(env.root.iterdir())
    assert app.s.turns[-1]["user"] == "/plugins add mon-plugin --i Ajoute /saluer"


def test_vercel_same_model_restarts_on_reasoning_stream(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-fake-only-key")
    slug = "deepseek/deepseek-v4.1-flash-1214"
    env.replies.extend(
        [
            {"token_pass": {}},
            {
                "data": [
                    {"id": slug, "model_eligibility": {"status": "eligible", "evaluated_runtime": "http"}}
                ],
                "request_context_availability": {"http": {"status": "available"}},
            },
        ]
    )
    app.execute("/provider vercel")

    def stream(_):
        send(app, "Fais la version courte")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='data: {"type":"response.reasoning_text.delta","delta":"invisible"}\n\n',
        )

    env.replies.extend([stream, done()])
    assert app.ask("Implémente la demande") == "Terminé"
    assert body(env, -2)["model"] == body(env)["model"] == slug
    assert body(env)["input"][-1]["content"] == "Fais la version courte"
    assert "invisible" not in str(body(env)) + str(app.s.turns)
