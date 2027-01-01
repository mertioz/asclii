"""Mode continu local. Aucun appel réseau, y compris dans les essais du processus détaché."""

import io
import json
import threading
import time

import httpx
import pytest
from rich.console import Console

from asclii import continuous as cont
from asclii import main
from asclii.application import App
from asclii.common import ASTRA, Problem
from asclii.models import VERCEL_FLASH
from asclii.provider import response_body
from asclii.state import Settings
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), width=140))
    app = App(env.store, ui, env.s, permission="auto", client=env.client)
    app.execute("/model sol max")
    yield app
    app.close()


def result(text="", *calls):
    return {
        "status": "completed",
        "output": list(calls),
        "output_text": text,
        "usage": {"input_tokens": 20, "output_tokens": 5},
    }


def tool(name, call_id, **args):
    return {"type": "function_call", "call_id": call_id, "name": name, "arguments": json.dumps(args)}


def test_astra_excluded_and_native_unchanged(app, env):
    for model in (ASTRA, ASTRA + "-2026-12-01"):
        app.execute("/model " + model)
        for arg in ("", " on", " status", " question"):
            with pytest.raises(Problem, match="/persistent"):
                app.execute("/continu" + arg)
        app.execute("/persistent on")
        assert app.s.persistent and not app.s.continuous
        body = response_body(model=model, items=[], instructions="", tools=[], options={"persistent": True})
        assert body["reasoning"] == {"experimental": {"persistent": {"deadline": "24h"}}}
        assert {"type": "clock"} in body["tools"]
        app.execute("/persistent off")
    assert not env.requests


@pytest.mark.parametrize("provider", ["openai", "deepseek", "vercel"])
def test_verify_work_and_tools_same_turn(app, env, provider, monkeypatch):
    if provider == "deepseek":
        monkeypatch.setenv("DEEPSEEK_API_KEY", "test-fake-only-key")
        app.execute("/provider deepseek")
    if provider == "vercel":
        monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-fake-only-key")
        env.replies.extend(
            [
                {"token_pass": {}},
                {
                    "data": [
                        {
                            "id": "deepseek/deepseek-v4.1-flash",
                            "model_eligibility": {"status": "eligible", "evaluated_runtime": "http"},
                        },
                        {
                            "id": "deepseek/deepseek-v4-pro",
                            "model_eligibility": {"status": "ineligible", "reason": "token_pass_key_scope"},
                        },
                    ],
                    "request_context_availability": {"http": {"status": "available"}},
                },
            ]
        )
        app.execute("/provider vercel")
        assert app.s.model == VERCEL_FLASH
    app.execute("/continu on")
    assert Settings.load(env.home).continuous and app.s.continuous
    env.replies.extend(
        [
            result("", tool("clock", "1")),
            result("premier brouillon"),
            result("", tool("write_file", "2", path="test.txt", content="corrigé")),
            result("", tool("read_file", "3", path="test.txt", start=1, count=1)),
            result("correction contrôlée"),
            result("CONTINU_OK\nC’est fait."),
        ]
    )
    assert app.ask("Crée puis vérifie test.txt.") == "C’est fait."
    bodies = [json.loads(r.content) for r in env.requests if r.method == "POST"]
    assert len(bodies) == 6 and len({b["model"] for b in bodies}) == 1
    assert all(not b.get("background") and "previous_response_id" not in b for b in bodies)
    assert all(
        "effort" not in b.get("reasoning", {}) and "experimental" not in b.get("reasoning", {})
        for b in bodies
    )
    assert all({t["name"] for t in b["tools"]} >= {"clock", "wait"} for b in bodies)
    stamp = json.loads(bodies[1]["input"][-1]["output"])
    assert 86390 < stamp["remaining_seconds"] <= 86400 and stamp["deadline"].endswith("Z")
    assert "premier brouillon" in str(bodies[2]["input"])
    assert "corrigé" in str(bodies[-1]["input"])
    assert not app.s.pending and len(app.s.turns) == 1
    assert "brouillon" not in str(app.s.turns)
    assert app.s.turns[0]["continu"]["reviews"] == 2
    assert app.s.turns[0]["continu"]["phase"] == "done"
    assert app.s.usage["requests"] == 6 and app.s.usage["output"] == 30
    assert env.ws.read("test.txt") == "corrigé"
    app.execute("/continu off")
    assert not Settings.load(env.home).continuous


def test_blocked_task_and_single_turn(app, env):
    env.replies.extend([result("bloqué"), result("CONTINU_BLOCKED\nAccès requis.")])
    assert app.execute("/continu vérifie le serveur") == "Accès requis."
    assert app.s.turns[-1]["continu"]["phase"] == "blocked"
    assert not app.s.continuous and not app.s.pending
    assert "obstacle" in app.ui.console.file.getvalue()
    env.replies.append(result("normal"))
    assert app.ask("nouvelle demande") == "normal"
    assert "continu" not in app.s.turns[-1]


def test_timeout_and_renew_without_tool_repetition(app, env, monkeypatch):
    class Clock:
        now = 1900000000

        def time(self):
            return self.now

        def sleep(self, n):
            self.now += n

    clock = Clock()
    monkeypatch.setattr(cont, "time", clock)

    def later(req):
        clock.now += cont.DAY + 1
        return httpx.Response(
            200, json=result("", tool("write_file", "1", path="test", content="une fois"))
        )

    env.replies.append(later)
    with pytest.raises(Problem, match="24 h"):
        app.execute("/continu écrire")
    assert not (env.root / "test").exists()
    old = app.s.pending["deadline"]
    with pytest.raises(Problem, match="24 h"):
        app.execute("/continue")
    assert len(env.requests) == 1
    app.execute("/continu renew")
    assert app.s.pending["deadline"] != old
    env.replies.extend([result("fait"), result("CONTINU_OK\nVérifié")])
    assert app.execute("/continue") == "Vérifié"
    assert app.s.turns[-1]["continu"]["renewals"] == 1 and len(app.s.turns[-1]["changes"]) == 1


def test_budget_pause_and_resume_during_review(app, env):
    app.execute("/budget 1")
    env.replies.extend([result("brouillon"), result("CONTINU_OK\nRésultat")])
    with pytest.raises(Problem, match="Pause après 1"):
        app.execute("/continu première tâche")
    first = env.store.get(app.s.id)
    assert not first.turns and first.pending["continu"]["phase"] == "review"
    deadline = first.pending["deadline"]
    app.switch_session(first)
    assert app.execute("/continue") == "Résultat"
    assert cont.utc(first.turns[0]["continu"]["until"]) == deadline
    assert len(env.requests) == 2


def test_stop_loop_when_no_verdict(app, env):
    env.replies.extend([result("brouillon"), result("brouillon")])
    with pytest.raises(Problem, match="sans progrès"):
        app.execute("/continu travail")
    assert app.s.pending["stage"] == "send" and not app.s.turns
    app.execute("/cancel")
    assert not app.s.pending and app.s.turns[-1]["interrupted"]


def test_pause_while_waiting_and_resume(app, env):
    env.replies.append(result("", tool("wait", "1", seconds=3)))
    errors = []

    def run():
        try:
            app.execute("/continu surveille")
        except Problem as ex:
            errors.append(str(ex))

    thread = threading.Thread(target=run)
    thread.start()
    end = time.monotonic() + 3
    while "wake" not in app.s.pending.get("continu", {}) and time.monotonic() < end:
        time.sleep(0.01)
    job = app.s.pending["continu"]
    assert cont.running(env.home, job)
    cont.signal(env.home, job, "pause")
    thread.join(4)
    assert errors and "suspendue" in errors[0] and not thread.is_alive()
    assert len(env.requests) == 1
    app.s.pending["continu"]["wake"] = time.time() - 1
    app.saved()
    env.replies.extend([result("terminé"), result("CONTINU_OK\nTout est prêt")])
    assert app.execute("/continue") == "Tout est prêt"
    assert len(env.requests) == 3


def test_cli_exclusions(env, monkeypatch):
    monkeypatch.chdir(env.root)
    for words in (
        ["--continu"],
        ["--continu", "-m", "sol", "--effort", "high"],
        ["--continu", "-m", "gpt-image-1"],
        ["--continu", "-m", "sol", "--persistent"],
    ):
        with pytest.raises(Problem):
            main.run(main.parser().parse_intermixed_args(words))


def test_non_native_local_chat(app, env):
    app.execute("/model gpt-audio-mini")
    env.replies.extend(
        [
            {"choices": [{"message": {"role": "assistant", "content": t}}]}
            for t in ["bilan", "CONTINU_OK\nfin"]
        ]
    )
    assert app.execute("/continu question") == "fin"
    assert all(r.url.path.endswith("chat/completions") for r in env.requests)
    assert len(app.s.turns) == 1


def test_more_then_validation(app, env):
    env.replies.extend(
        [
            result("Essai 1"),
            result("CONTINU_MORE\nAffiner"),
            result("Essai 2"),
            result("CONTINU_OK\nBilan final"),
        ]
    )
    assert app.execute("/continu affine") == "Bilan final"
    assert len(env.requests) == 4


def test_native_mode_switch_excludes_continuous(app, env):
    app.execute("/continu on")
    app.execute("/model astra")
    assert not app.s.continuous and not Settings.load(env.home).continuous
    app.execute("/persistent on")
    assert app.s.persistent
    with pytest.raises(Problem, match="/persistent"):
        app.execute("/continu")
    assert app.s.persistent and not env.requests


@pytest.mark.parametrize(("detach", "approval"), [(True, False), (False, False), (True, True)])
def test_real_worker_with_local_responses(app, env, monkeypatch, detach, approval):
    """Le sous-processus possède le vrai moteur ; seule la réponse API est simulée."""
    import subprocess

    original = subprocess.Popen
    snippet = """
from asclii.provider import OpenAI
import time
def local(self, body, delta):
    assert body['model']=='gpt-6.2-sol'
    if body['input'][-1].get('content') == 'Autorisation':
        time.sleep(0.45)
        return {'status': 'completed', 'output': [{'type': 'function_call', 'call_id': 'a',
            'name': 'write_file', 'arguments': '{"path":"test.txt","content":"test"}'}]}
    if body['input'][-1].get('content') == 'Contrôle local':
        time.sleep(0.45)
        return {'status':'completed','output_text':'premier jet'}
    return {'status':'completed','output_text':'CONTINU_OK\\nTravail final'}
OpenAI.response=local
"""

    def spawn(args, *pos, **kw):
        if args[-1] == "--continu-worker":
            args = args.copy()
            args[args.index("-c") + 1] = args[args.index("-c") + 1].replace(
                "from asclii.main import main;", "\n" + snippet + "\nfrom asclii.main import main;"
            )
            assert app.client.key not in str(args) + str(kw["env"])
        return original(args, *pos, **kw)

    monkeypatch.setattr(subprocess, "Popen", spawn)
    app.client.transport = None
    app.worker_enabled = True
    app.execute("/continu on")
    if approval:
        app.permission = "ask"
    out = app.ask("Autorisation" if approval else "Contrôle local", detach=detach)
    if detach:
        assert out == "" and cont.running(env.home, app.s.pending["continu"])
        with pytest.raises(Problem, match="déjà en cours"):
            app.execute("/continue")
    else:
        assert out == "Travail final"
    stop = time.monotonic() + 7
    while time.monotonic() < stop and (pending := env.store.get(app.s.id).pending):
        if not cont.running(env.home, pending["continu"]):
            break
        time.sleep(0.05)
    saved = env.store.get(app.s.id)
    if approval:
        assert saved.pending["stage"] == "tools" and "inflight" not in saved.pending
        assert "Autorisation expirée" in saved.pending["continu"]["notice"]
        assert not (env.root / "test.txt").exists()
        app.execute("/cancel")
        assert not env.store.get(app.s.id).pending
        return
    assert saved.last == "Travail final" and not saved.pending
    assert saved.usage["requests"] == 2


def test_truncated_draft_never_runs_partial_tool(app, env):
    cut = result("fragment", tool("write_file", "partial", path="oops.txt", content="incomplet"))
    cut.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
    env.replies.extend([cut, result("texte complet"), result("CONTINU_OK\nRéponse finale")])
    with pytest.raises(Problem, match="tronquée"):
        app.execute("/continu réponse")
    assert app.s.pending["continu"]["draft"] == "fragment" and not app.s.turns
    assert len(env.requests) == 1 and not (env.root / "oops.txt").exists()
    assert app.execute("/continue") == "Réponse finale"
    assert app.s.usage["requests"] == 3 and "fragment" not in str(app.s.turns)
    assert "fragment" in str(json.loads(env.requests[1].content)["input"])


def test_switch_key_during_review(app, env):
    keys = [app.client.key, "fake-local-backup-key"]
    app.client.configure_keys(keys, env.store.config)
    env.replies.extend([result("premier jet"), httpx.Response(429), result("CONTINU_OK\nFini")])
    assert app.execute("/continu question") == "Fini"
    assert len(env.requests) == 3 and env.requests[1].content == env.requests[2].content
    assert [r.headers["authorization"] for r in env.requests] == ["Bearer " + k for k in (keys[0], *keys)]
    assert len(app.s.usage_by_key) == 2


def test_review_stops_after_four_different_unverified_answers(app, env):
    env.replies.extend(result(f"Brouillon {i}") for i in range(4))
    env.replies.append(result("CONTINU_OK\nTerminé"))
    with pytest.raises(Problem, match="sans progrès"):
        app.execute("/continu vérifie")
    assert len(env.requests) == 4 and not app.s.turns
    assert app.execute("/continue") == "Terminé"


@pytest.mark.parametrize("event", ["pause", "cancel", "expiry"])
def test_continuous_guard_after_approval(app, env, monkeypatch, event):
    """Une autorisation tardive ne déclenche pas d’action après l’ordre d’arrêt."""
    app.permission = "ask"
    env.replies.extend(
        [
            result("", tool("write_file", "1", path="test.txt", content="approuvé")),
            result("Travail"),
            result("CONTINU_OK\nTerminé"),
        ]
    )

    def late(_):
        job = app.s.pending["continu"]
        if event == "expiry":
            job["until"] = time.time() - 1
        else:
            cont.signal(env.home, job, event)
        return True

    monkeypatch.setattr(app.ui, "confirm", late)
    with pytest.raises(Problem, match="suspendue|annulée|24 h"):
        app.execute("/continu écris")
    assert not (env.root / "test.txt").exists()
    assert len(env.requests) == 1
    if event == "cancel":
        assert app.s.turns[-1]["continu"]["phase"] == "cancelled"
        return
    assert app.s.pending["stage"] == "tools" and "inflight" not in app.s.pending
    if event == "expiry":
        app.execute("/continu renew")
    approvals = []
    monkeypatch.setattr(app.ui, "confirm", lambda text: approvals.append(text) or True)
    assert app.execute("/continue") == "Terminé"
    assert len(approvals) == 1 and len(app.s.turns[-1]["changes"]) == 1
    assert env.ws.read("test.txt") == "approuvé"
