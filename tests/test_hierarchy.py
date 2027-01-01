"""Simulations hors ligne du changement de clé et des droits Vercel."""

import io
import json

import httpx
import pytest
from rich.console import Console

from asclii.application import App
from asclii.common import ASTRA, Problem
from asclii.models import FLASH, VERCEL_FLASH
from asclii.provider import APIError, make_client
from asclii.state import Session, Vault
from asclii.ui import UI

TOKENS = [f"fake-token-number-{i:04}" for i in range(45)]
OK = {"status": "completed", "output_text": "Réponse", "usage": {"input_tokens": 11, "output_tokens": 5}}


def catalogue(levels=("none", "low", "high", "max"), *, limited=True, model=VERCEL_FLASH):
    rows = [
        {
            "id": model.replace("vercel/", "deepseek/"),
            "model_eligibility": {"status": "eligible", "evaluated_runtime": "http"},
            "reasoning_options": [{"type": "effort", "values": list(levels)}],
        }
    ]
    rows.append(
        {
            "id": "deepseek/deepseek-v4-pro",
            "model_eligibility": {
                "status": "ineligible" if limited else "eligible",
                "reason": "token_pass_key_scope" if limited else "",
                "evaluated_runtime": "http",
            },
        }
    )
    return {"data": rows, "request_context_availability": {"http": {"status": "available"}}}


@pytest.fixture
def create(env):
    apps = []

    def factory(provider="openai", count=3):
        model = {"openai": ASTRA, "deepseek": FLASH, "vercel": VERCEL_FLASH}[provider]
        vault = env.store.vaults[provider]
        vault.edit(TOKENS[:count], temporary=True)
        client = make_client(provider, TOKENS[0], env.store.config, transport=env.client.transport)
        client.home = env.home
        client.configure_keys(vault.keys(), env.store.config)
        ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), width=180))
        a = App(env.store, ui, Session(str(env.root), model), client=client)
        apps.append(a)
        return a

    yield factory
    for app in apps:
        app.close()


def posts(env):
    return [r for r in env.requests if r.method == "POST"]


def auth(requests):
    return [r.headers["authorization"].removeprefix("Bearer ") for r in requests]


@pytest.mark.parametrize("provider", ["openai", "deepseek", "vercel"])
def test_identical_request_and_accounting(provider, create, env):
    a = create(provider)
    for i in range(3):
        if provider == "vercel":
            env.replies.extend([{"token_pass": {}}, catalogue()])
        env.replies.append([httpx.Response(401), httpx.Response(429), OK][i])
    a.s.effort = "high"
    a.s.turns.append({"user": "ma consigne", "assistant": "ma réponse", "model": a.s.model})
    a.attachments.append({"type": "text", "name": "detail.md", "text": "mon fichier"})
    original = a.s.model, a.s.id
    assert a.ask("analyse les éléments du projet") == "Réponse"
    requests = posts(env)
    assert auth(requests) == TOKENS[:3]
    assert len({r.content for r in requests}) == 1
    assert len({r.url for r in requests}) == 1
    body = json.loads(requests[0].content)
    assert "ma consigne" in str(body) and "mon fichier" in str(body)
    assert body["reasoning"]["effort"] == "high"
    assert (a.s.model, a.s.id) == original and len(a.s.turns) == 2
    assert a.s.usage["requests"] == 1 and a.s.last_key_id == a.client.chain[2].usage_id
    assert list(a.s.usage_by_key) == [a.s.last_key_id]
    assert not any(
        token in str(vars(env.store.get(a.s.id))) + a.ui.console.file.getvalue() for token in TOKENS
    )


def test_vercel_skips_incompatible_effort_paid_and_unavailable(create, env):
    a = create("vercel", 5)
    a.s.effort = "max"
    env.replies.extend(
        [
            {},
            catalogue(),
            httpx.Response(403, json={"error": {"code": "no_providers_available"}}),
            {},
            catalogue(("low", "high")),
            {},
            catalogue(limited=False),
            {},
            catalogue(model=VERCEL_FLASH + "-1017"),
            {},
            catalogue(),
            OK,
        ]
    )
    assert a.ask("Fais le point") == "Réponse"
    assert auth(posts(env)) == [TOKENS[0], TOKENS[4]]
    assert posts(env)[0].content == posts(env)[1].content


def test_vercel_rejected_catalog(create, env):
    a = create("vercel", 2)
    env.replies.extend([httpx.Response(401), {}, catalogue(), OK])
    assert a.ask("Bonjour") == "Réponse"
    assert auth(posts(env)) == [TOKENS[1]]


def test_resume_no_tool_replay_and_original_context(create, env):
    a = create("deepseek", 2)
    (env.root / "memo.txt").write_text("valeur initiale")
    call = {
        "type": "function_call",
        "name": "read_file",
        "arguments": json.dumps({"path": "memo.txt", "start": 1, "count": 3}),
        "call_id": "read-1",
    }
    env.replies.extend(
        [{"status": "completed", "output": [call]}, httpx.Response(402), httpx.Response(429)]
    )
    with pytest.raises(Problem, match="conservé"):
        a.ask("Lis memo.txt")
    old = env.store.get(a.s.id)
    (env.root / "memo.txt").write_text("ne pas relire")
    assert old.pending["stage"] == "send"
    a.switch_session(old)
    a.vault.edit(TOKENS[:3], temporary=True)
    a.refresh_keys("deepseek")
    env.replies.extend([httpx.Response(402), httpx.Response(429), OK])
    assert a.execute("/continue") == "Réponse"
    assert len({r.content for r in posts(env)[1:]}) == 1
    assert "valeur initiale" in posts(env)[-1].content.decode()
    assert auth(posts(env)) == [TOKENS[i] for i in [0, 0, 1, 0, 1, 2]]
    assert a.s.usage["requests"] == 2


def test_40_keys_and_order_resets_at_new_turn(create, env):
    a = create(count=40)
    env.replies.extend([*[httpx.Response(429) for _ in range(39)], OK, OK])
    a.ask("Réponds au premier tour")
    a.ask("Réponds au second tour")
    assert auth(posts(env)) == TOKENS[:40] + TOKENS[:1]
    assert a.s.usage["requests"] == 2


@pytest.mark.parametrize("code", [400, 403, 404, 500, 502, 503])
def test_never_retry_unrelated_errors(create, env, code):
    a = create()
    env.replies.append(httpx.Response(code))
    with pytest.raises(APIError):
        a.ask("question")
    assert len(posts(env)) == 1


def test_no_retry_after_partial_stream(create, env):
    a = create()
    env.replies.append(
        httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='data: {"type":"response.output_text.delta","delta":"déjà reçu"}\n\n',
        )
    )
    with pytest.raises(APIError):
        a.ask("question")
    assert len(posts(env)) == 1 and a.s.pending["stage"] == "submitting"


def test_media_switch(create, env):
    a = create()
    env.replies.extend([httpx.Response(401), {"results": [{"flagged": False}]}])
    a.execute("/moderate essai")
    assert auth(posts(env)) == TOKENS[:2] and a.s.last_key_id == a.client.chain[1].usage_id


def test_prompted_add_remove_and_reorder(create, env, monkeypatch):
    a = create(count=1)

    def ask(*args, secret):
        assert secret
        return TOKENS[1]

    monkeypatch.setattr(a.ui, "ask", ask)
    env.replies.append({"data": [{"id": ASTRA}]})
    a.execute("/keys add session")
    assert [c.key for c in a.client.chain] == TOKENS[:2]
    with pytest.raises(Problem, match="déjà"):
        a.execute("/keys add session")
    a.execute("/keys move 2 1")
    assert a.client.key == TOKENS[1]
    monkeypatch.setattr(a.ui, "confirm", lambda _: True)
    a.execute("/keys remove 2")
    assert a.vault.keys() == [TOKENS[1]]
    a.execute("/keys list")
    assert not any(k in a.ui.console.file.getvalue() for k in TOKENS)


@pytest.mark.parametrize("provider", ["openai", "deepseek", "vercel"])
def test_persistent_collection_migration_no_env_leaks(env, monkeypatch, provider):
    stored = {}

    def secret(self, op, value=""):
        if op == "store":
            stored[self.provider] = value
        if op == "clear":
            stored.pop(self.provider, None)
        return stored.get(self.provider, "")

    monkeypatch.setattr(Vault, "_secret", secret)

    def fresh():
        v = Vault(env.home, provider)
        v.keyring = True
        return v

    v = fresh()
    v.save(TOKENS[0])
    assert stored[provider] == TOKENS[0]
    v.edit(TOKENS[:40])
    assert fresh().keys() == TOKENS[:40]
    assert not any(t in v.marker.read_text() for t in TOKENS)
    monkeypatch.setenv(v.env, TOKENS[40])
    restored = fresh()
    restored.edit([*restored.keys(), TOKENS[41]], temporary=True)
    restored.edit([*restored.keys(), TOKENS[42]])
    assert TOKENS[40] not in stored[provider] and TOKENS[41] not in stored[provider]
    assert fresh().keys() == [TOKENS[40], *TOKENS[:40], TOKENS[42]]


def test_remote_poll_and_cancel_use_accepting_key(create, env):
    a = create(count=2)
    env.replies.extend(
        [
            httpx.Response(429),
            {"id": "resp_first", "status": "queued"},
            {"id": "resp_first", "status": "cancelled"},
        ]
    )
    a.ask("Question à distance", detach=True)
    assert a.s.pending["stage"] == "poll"
    saved = env.store.get(a.s.id)
    a.switch_session(saved)
    a.execute("/cancel")
    assert auth(env.requests) == [TOKENS[0], TOKENS[1], TOKENS[1]]
    assert env.requests[-1].url.path.endswith("/resp_first/cancel")


def test_do_not_retry_timeout(create, env):
    a = create(count=3)

    def timeout(req):
        raise httpx.ReadTimeout("Délai", request=req)

    env.replies.append(timeout)
    with pytest.raises(APIError):
        a.ask("test")
    assert a.s.pending["stage"] == "submitting"
    assert len(env.requests) == 1


def test_new_catalog_and_chat_key_rolling(create, env):
    a = create()
    env.replies.extend([httpx.Response(401), httpx.Response(402), {"data": [{"id": "gpt-4o"}]}])
    a.execute("/models list")
    assert auth(env.requests) == TOKENS[:3]
    a.execute("/model gpt-audio-mini")
    env.replies.extend(
        [httpx.Response(429), {"choices": [{"message": {"role": "assistant", "content": "Bonjour"}}]}]
    )
    assert a.ask("Texte") == "Bonjour"
    assert posts(env)[0].content == posts(env)[1].content
    assert auth(posts(env)) == TOKENS[:2]


def test_key_rotation_independent_between_agents(create, env):
    from asclii.keyroute import KeyRoute

    a = create()
    first = KeyRoute(a.client, a.ui)
    other = KeyRoute(a.client, a.ui)
    rejected = APIError("Quota", 429)
    rejected.key_rejected = True
    assert first.advance(rejected)
    assert first.current.key == TOKENS[1]
    assert other.current.key == a.client.key == TOKENS[0]


def test_changes_propagate_between_terminal_and_mobile(env, monkeypatch):
    entries = {}

    def secret(self, op, value=""):
        if op == "store":
            entries[self.provider] = value
        if op == "clear":
            entries.pop(self.provider, None)
        return entries.get(self.provider, "")

    monkeypatch.setattr(Vault, "_secret", secret)
    shared = env.store.vaults["openai"]
    shared.keyring = True
    shared.save(TOKENS[0])
    app = App(env.store, UI(env.store.config, interactive=False), env.s)
    other = Vault(env.home, "openai")
    other.keyring = True
    other.edit(TOKENS[:3])
    with pytest.raises(Problem, match="autre terminal"):
        shared.edit([TOKENS[0], TOKENS[4]])
    app.execute("/keys list")
    assert [c.key for c in app.client.chain] == TOKENS[:3]
    other.forget()
    app.execute("/keys list")
    assert not app.client.key and not app.client.backups
    app.close()


@pytest.mark.parametrize("status", [402, 429])
def test_add_backup_after_first_key_exhausted(create, env, monkeypatch, status):
    a = create("deepseek", 1)
    env.replies.append(httpx.Response(status))
    with pytest.raises(Problem):
        a.ask("Conserve cette consigne")
    saved = env.store.get(a.s.id)
    assert saved.pending["stage"] == "send" and not saved.usage["requests"]
    a.switch_session(saved)
    monkeypatch.setattr(a.ui, "ask", lambda *args, **kwargs: TOKENS[1])
    env.replies.extend([{"data": [{"id": FLASH}]}, httpx.Response(status), OK])
    a.execute("/keys add session")
    assert a.execute("/continue") == "Réponse"
    assert auth(posts(env)) == [TOKENS[0], TOKENS[0], TOKENS[1]]
    assert len({r.content for r in posts(env)}) == 1
    assert a.s.usage["requests"] == 1 and not a.s.pending


def test_usage_lists_unused_backups_across_providers(create, env):
    from asclii.provider import usage_id

    app = create("deepseek", 3)
    env.store.vaults["openai"].edit([TOKENS[3]], temporary=True)
    app.execute("/usage keys")
    app.execute("/usage key " + usage_id("openai", TOKENS[3]))
    app.execute("/usage key " + usage_id("deepseek", TOKENS[1]))
    text = app.ui.console.file.getvalue()
    assert all(usage_id("deepseek", token) in text for token in TOKENS[:3])
    assert usage_id("openai", TOKENS[3]) in text
    assert text.count("Aucun appel attribué") == 2
    assert not any(token in text for token in TOKENS)
    assert not env.requests
