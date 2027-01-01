"""Contrôle du même moteur par téléphone, en local sans liaison à un fournisseur réel."""

import json
import socket
import threading
from contextlib import contextmanager

import httpx
import pytest

from asclii.commands import load_commands
from asclii.mobile import Channel, serve
from asclii.provider import OpenAI
from asclii.state import Session


@contextmanager
def phone(env, host=None):
    desktop, phone = socket.socketpair()
    phone.settimeout(4)
    failures = []

    def run():
        with desktop:
            try:
                if host is None:
                    serve(desktop, "Wi-Fi", home=env.home, root=env.root)
                else:
                    host.attach(desktop, "Wi-Fi")
            except (EOFError, ConnectionError):
                return
            except Exception as exc:
                failures.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        ui = Channel(phone)
        packet = ui.recv()
        assert packet["type"] == "hello" and {c[0] for c in packet["commands"]} == set(
            load_commands().commands
        )
        assert packet["transport"] == "Wi-Fi"
        ui.hello = packet
        yield ui
    finally:
        phone.close()
        worker.join(timeout=3)
        assert not worker.is_alive()
        assert not failures


def receive(ui, event="ready"):
    data = []
    while True:
        item = ui.recv()
        data.append(item)
        if item["type"] == event:
            return data


def test_history_navigation_live_changes_and_permissions(env):
    s = Session(str(env.root))
    s.turns = [{"user": f"Question {i}", "assistant": f"Réponse {i}", "model": s.model} for i in range(40)]
    env.store.save(s)
    with phone(env) as ui:
        ui.send("run", text="/sessions all")
        prompt = receive(ui, "prompt")[-1]
        assert prompt["items"][0][0] == s.short
        ui.send("reply", nonce=prompt["nonce"], value="0")
        events = receive(ui)
        page = next(e for e in events if e["type"] == "history")
        assert page["before"] == 10 and page["items"][-1][1] == "Réponse 39"
        ui.send("older", before=10)
        assert receive(ui)[0]["items"][0][1] == "Réponse 0"
        s.turns.append({"user": "PC", "assistant": "nouvelle réponse", "model": s.model})
        env.store.save(s)
        ui.send("sync")
        assert receive(ui, "pong")[0]["items"][-1][1] == "nouvelle réponse"
        ui.send("run", text="/permission full")
        prompt = receive(ui, "prompt")[-1]
        assert prompt["mode"] == "confirm"
        ui.send("reply", nonce="périmé", value="yes")
        events = receive(ui)
        assert events[-2]["permission"] == "ask" and "périmée" in str(events)
        ui.send("run", text="/new")
        assert receive(ui)[-2]["id"] == ""
        ui.send("run", text="/status")
        assert "Autorisations" in str(receive(ui))


def test_mobile_command_confirmation_refused(env):
    with phone(env) as ui:
        ui.send("run", text="/shell printf TEST")
        prompt = receive(ui, "prompt")[-1]
        assert prompt["mode"] == "confirm" and "printf TEST" in prompt["title"]
        ui.send("reply", nonce=prompt["nonce"], value="")
        assert not any(e.get("kind") == "tool_result" for e in receive(ui))


def test_mobile_key_prompt_and_sse(env, monkeypatch):
    init = OpenAI.__init__

    def start(self, k="", org="", project="", **kw):
        init(self, k, org, project, transport=env.client.transport)

    monkeypatch.setattr(OpenAI, "__init__", start)
    token = "fake-local-credential-abcdefgh"
    response = {
        "type": "response.completed",
        "response": {
            "status": "completed",
            "output_text": "Réponse test",
            "usage": {"input_tokens": 8, "output_tokens": 5},
        },
    }
    delta = {"type": "response.output_text.delta", "delta": "Réponse"}
    env.replies.extend(
        [
            {"data": [{"id": env.s.model}]},
            httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text="".join("data: " + json.dumps(e) + "\n\n" for e in (delta, response)),
            ),
        ]
    )
    with phone(env) as ui:
        ui.send("run", text="/connect openai session")
        prompt = receive(ui, "prompt")[-1]
        assert prompt["mode"] == "secret"
        ui.send("reply", nonce=prompt["nonce"], value=token)
        assert token not in str(receive(ui))
        ui.send("run", text="Bonjour")
        events = receive(ui)
        assert any(e["type"] == "delta" for e in events)
        assert any(e.get("text") == "Réponse test" for e in events)
        assert token not in str(events)
        assert env.store.get(events[-2]["id"]).last == "Réponse test"
        ui.send("run", text="/models")
        choice = receive(ui, "prompt")[-1]
        assert choice["mode"] == "pick"
        ui.send("reply", nonce=choice["nonce"], value="")
        receive(ui)


def test_invalid_packet():
    a, b = socket.socketpair()
    with a, b:
        a.sendall(b"\xff" * 4)
        with pytest.raises(EOFError):
            Channel(b).recv()


def test_disconnect_never_grants_confirmation():
    a, b = socket.socketpair()
    with a, b:
        link = Channel(a)
        b.close()
        link.send("delta", text="déjà reçu")
        assert link.offline
        with pytest.raises(EOFError):
            link.send("prompt", mode="confirm")


def test_mobile_command_aliases_and_model_choice(env):
    with phone(env) as ui:
        ui.send("run", text="/models")
        menu = receive(ui, "prompt")[-1]
        assert menu["mode"] == "pick"
        choice = next(i for i, row in enumerate(menu["items"]) if row[0] == "gpt-6.2-sol")
        ui.send("reply", nonce=menu["nonce"], value=str(choice))
        assert receive(ui)[-2]["model"] == "gpt-6.2-sol"
        ui.send("run", text="/profile")
        assert "OpenAI" in str(receive(ui))
        ui.send("run", text="/connect --stdin")
        assert "champ masqué" in str(receive(ui))
        ui.send("run", text="/veille")
        assert receive(ui)[0]["type"] == "demo"
        ui.send("run", text="/q")
        assert receive(ui)[-1]["closed"]


def test_shared_profile_reconnect_live_refresh_and_provider_isolation(env):
    from asclii.state import Settings

    other = Session(str(env.root), "deepseek-flash")
    env.store.save(other)
    s = Session(str(env.root), "gpt-4o", "auto")
    s.turns = [{"user": "ancien", "assistant": "préserver", "model": s.model}]
    env.store.save(s)
    cfg = Settings.load(env.home)
    cfg.model = "gpt-6.2-sol"
    cfg.effort = "high"
    cfg.permission = "full"
    cfg.thinking = True
    cfg.save(env.home)
    with phone(env) as ui:
        assert ui.hello["permission"] == "full" and ui.hello["reasoning_summary"]
        ui.send("reopen", id=s.id)
        events = receive(ui)
        assert events[-2]["model"] == cfg.model and events[-2]["effort"] == "high"
        assert events[0]["items"][0][1] == "préserver"
        assert env.store.get(s.id).model == "gpt-4o"
        cfg.effort = "low"
        cfg.permission = "auto"
        cfg.save(env.home)
        ui.send("sync")
        state = receive(ui, "pong")[0]
        assert state["effort"] == "low" and state["permission"] == "auto"
        ui.send("run", text="/permission ask")
        assert receive(ui)[-2]["permission"] == "ask" and Settings.load(env.home).permission == "ask"
        cfg.model = "deepseek-flash"
        cfg.effort = "max"
        cfg.save(env.home)
        ui.send("sync")
        events = receive(ui, "pong")
        assert events[0]["items"] == [] and events[-2]["model"] == cfg.model
        assert events[-2]["permission"] == "ask"
        assert env.store.get(s.id).turns == s.turns
    with phone(env) as ui:
        ui.send("reopen", id=s.id)
        events = receive(ui)
        assert events[-2]["model"] == cfg.model
        assert not any(e["type"] == "history" for e in events)


def test_mobile_persistent_reasoning_and_pending_turn(env):
    from asclii.state import Settings

    cfg = Settings.load(env.home)
    cfg.effort = "max"
    cfg.persistent = True
    cfg.save(env.home)
    old = Session(str(env.root), "gpt-5.4", "low")
    old.pending = {"stage": "send", "model": old.model}
    env.store.save(old)
    with phone(env) as ui:
        assert ui.hello["effort"] == "persistent"
        ui.send("reopen", id=old.id)
        actual = receive(ui)[-2]
        assert actual["model"] == old.model and actual["effort"] == "low" and actual["pending"]


@pytest.mark.parametrize("reconnect", [True, False])
def test_finish_after_disconnect(env, monkeypatch, reconnect):
    from asclii.mobile import MobileHost
    from asclii.state import Settings

    host = MobileHost(home=env.home, root=env.root)
    waiting = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    requests = []

    def mock(req):
        requests.append(json.loads(req.content))
        i = len(requests)
        if i == 1:
            waiting.set()
            assert release.wait(5)
        if i == 5:
            return httpx.Response(200, json={"status": "completed", "output_text": "Terminé et vérifié"})
        calls = [
            ("write_file", {"path": "essai.txt", "content": "premier"}),
            (
                "edit_file",
                {"path": "essai.txt", "old_text": "premier", "new_text": "modifié", "replace_all": False},
            ),
            ("run_shell", {"command": "echo verification", "timeout": 10}),
            ("delete_file", {"path": "essai.txt"}),
        ]
        name, args = calls[i - 1]
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "name": name,
                        "arguments": json.dumps(args),
                        "call_id": str(i),
                    }
                ],
            },
        )

    original = OpenAI.__init__

    def start(self, k="", org="", project="", **kw):
        original(self, k, org, project, transport=httpx.MockTransport(mock))

    monkeypatch.setattr(OpenAI, "__init__", start)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-local-api-credential")
    original_release = host._release

    def closed():
        original_release()
        finished.set()

    monkeypatch.setattr(host, "_release", closed)
    Settings(permission="full", effort="high").save(env.home)
    with phone(env, host) as ui:
        ui.send("run", text="Crée, modifie, vérifie et retire le fichier")
        first = receive(ui, "working")[-1]["id"]
        assert waiting.wait(3)
    assert host.busy
    if reconnect:
        with phone(env, host) as ui:
            assert ui.hello["busy"] and ui.hello["id"] == first
            ui.send("sync")
            assert receive(ui, "pong")[-1]["type"] == "pong"
            release.set()
            events = receive(ui)
            assert not any(e["type"] == "prompt" for e in events)
            assert any(e.get("text") == "Terminé et vérifié" for e in events)
    else:
        release.set()
        assert finished.wait(5)
        with phone(env, host) as ui:
            assert not ui.hello["busy"] and ui.hello["recover"] == first
            ui.send("reopen", id=first)
            assert receive(ui)[0]["items"][-1][1] == "Terminé et vérifié"
    final = env.store.get(first)
    assert not final.pending and not final.turns[-1]["interrupted"]
    assert len(final.turns[-1]["changes"]) == 3 and len(requests) == 5
    assert all(r["reasoning"]["effort"] == "high" for r in requests)
    assert "verification" in requests[3]["input"][-1]["output"]
    assert not (env.root / "essai.txt").exists()


def test_waiting_approval_survives_reconnect_and_only_once(env):
    from asclii.mobile import MobileHost
    from asclii.state import Settings

    Settings(permission="auto").save(env.home)
    host = MobileHost(home=env.home, root=env.root)
    with phone(env, host) as ui:
        ui.send("run", text="/shell echo ok")
        old = receive(ui, "prompt")[-1]
    assert host.busy and host.question
    with phone(env, host) as ui:
        assert ui.hello["busy"]
        new = receive(ui, "prompt")[-1]
        assert new["title"] == old["title"] and new["nonce"] != old["nonce"]
        ui.send("reply", nonce=new["nonce"], value="yes")
        events = receive(ui)
        outputs = [e for e in events if e.get("kind") == "tool_result"]
        assert len(outputs) == 1 and "ok" in outputs[0]["text"]


def test_full_mobile_explicit_then_persistent(env):
    from asclii.state import Settings

    with phone(env) as ui:
        ui.send("run", text="/permission")
        menu = receive(ui, "prompt")[-1]
        assert [row[0] for row in menu["items"]] == ["ask", "auto", "full", "read"]
        ui.send("reply", nonce=menu["nonce"], value="2")
        confirm = receive(ui, "prompt")[-1]
        assert confirm["mode"] == "confirm" and "redémarrage" in confirm["title"]
        ui.send("reply", nonce=confirm["nonce"], value="yes")
        assert receive(ui)[-2]["permission"] == "full"
    assert Settings.load(env.home).permission == "full"
    with phone(env) as ui:
        assert ui.hello["permission"] == "full"
        ui.send("run", text="!echo test")
        events = receive(ui)
        assert any(e.get("kind") == "tool_result" for e in events)
        assert all(e.get("type") != "prompt" for e in events)
        ui.send("run", text="/permission auto")
        assert receive(ui)[-2]["permission"] == "auto"
    assert Settings.load(env.home).permission == "auto"


@pytest.mark.parametrize("destination", ["0", "1"])
def test_keys_export_on_mobile(env, monkeypatch, destination):
    import base64
    import io

    import pyzipper

    password = "unique fictional password with spaces"
    key = "fake-mobile-export-credential"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    with phone(env) as ui:
        ui.send("run", text="/keys export")
        for _ in range(2):
            question = receive(ui, "prompt")[-1]
            assert question["mode"] == "secret" and "mot de passe" in question["title"].lower()
            ui.send("reply", nonce=question["nonce"], value=password)
        events = receive(ui, "prompt")
        picker = events[-1]
        assert picker["mode"] == "pick" and picker["selected"] == "pc"
        ui.send("reply", nonce=picker["nonce"], value=destination)
        events += receive(ui)
        assert password not in str(events) and key not in str(events)
        copies = [e for e in events if e["type"] == "key_archive"]
        assert len(copies) == int(destination)
        if copies:
            data = base64.b64decode(copies[0]["payload"])
            assert data == (env.home / "exports" / copies[0]["name"]).read_bytes()
            with pyzipper.AESZipFile(io.BytesIO(data)) as archive:
                item = json.loads(archive.read("asclii-keys.json", pwd=password.encode()))
                assert item["providers"]["openai"][0]["api_key"] == key


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_phone_control_continuous_during_call(env, monkeypatch, action):
    from asclii.state import Settings

    release = threading.Event()
    calls = []

    def mock(req):
        calls.append(req)
        assert release.wait(5)
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output_text": "brouillon" if len(calls) == 1 else "CONTINU_OK\nFin",
                "usage": {"input_tokens": 11, "output_tokens": 5},
            },
        )

    original = OpenAI.__init__

    def start(self, k="", org="", project="", **kw):
        original(self, k, org, project, transport=httpx.MockTransport(mock))

    monkeypatch.setattr(OpenAI, "__init__", start)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-local-api-credential")
    Settings(model="gpt-6.2-sol", continuous=True).save(env.home)
    with phone(env) as ui:
        assert ui.hello["continu"] and ui.hello["continu_eligible"] and not ui.hello["native_persistent"]
        ui.send("run", text="Contrôle")
        state = receive(ui, "working")[-1]
        assert state["deadline"].endswith("Z")
        session = state["id"]
        ui.send("control", id="autre", action="cancel")
        ui.send("control", id=session, action="status")
        assert "échéance" in receive(ui, "line")[-1]["text"]
        ui.send("control", id=session, action=action)
        assert "demandée" in receive(ui, "line")[-1]["text"]
        release.set()
        events = receive(ui)
        saved = env.store.get(session)
        assert len(calls) == saved.usage["requests"] == 1
        assert saved.usage["input"] == 11
        if action == "pause":
            assert events[-2]["continu_task"] and saved.pending["stage"] == "result"
            ui.send("run", text="/continue")
            assert not receive(ui)[-2]["continu_task"]
            saved = env.store.get(session)
            assert saved.last == "Fin" and len(calls) == saved.usage["requests"] == 2
        else:
            assert not saved.pending and saved.turns[-1]["continu"]["phase"] == "cancelled"


def test_stale_command_not_applied_to_another_view(env):
    from asclii.state import Settings

    s = Session(str(env.root))
    env.store.save(s)
    with phone(env) as ui:
        ui.send("reopen", id=s.id)
        shown = receive(ui)[-2]
        view = {k: shown[k] for k in ("id", "revision", "task", "permission", "model", "effort")}
        s.name = "Modifiée sur PC"
        env.store.save(s)
        ui.send("run", text="/continu on", **view)
        events = receive(ui)
        assert any(e["type"] == "rejected" for e in events)
        assert env.store.get(s.id).revision == s.revision
        view["revision"] = s.revision
        ui.send("run", text="/rename test", **{**view, "id": "autre"})
        assert any(e["type"] == "rejected" for e in receive(ui))
        cfg = Settings.load(env.home)
        cfg.permission = "full"
        cfg.motifs = {"think": "atome", "tool": "infini"}
        cfg.save(env.home)
        ui.send("run", text="/rename test", **view)
        data = receive(ui)
        assert data[-2]["motifs"] == cfg.motifs
        assert any(e["type"] == "rejected" for e in data)
        assert env.store.get(s.id).name == s.name
        ui.send("run", text="/rename test", **{**view, "permission": "full"})
        assert receive(ui)[-2]["name"] == "test"


def test_reopen_pending_after_provider_change(env):
    s = Session(str(env.root), "deepseek-flash")
    s.pending = {"stage": "send", "model": s.model}
    env.store.save(s)
    with phone(env) as ui:
        ui.send("reopen", id=s.id)
        current = receive(ui)[-2]
        assert current["id"] == s.id and current["model"] == s.model and current["pending"]
