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
def phone(env):
    desktop, phone = socket.socketpair()
    phone.settimeout(4)
    failures = []

    def run():
        with desktop:
            try:
                serve(desktop, "Wi-Fi", home=env.home, root=env.root)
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
        ui.send("run", text="/permissions full")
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
