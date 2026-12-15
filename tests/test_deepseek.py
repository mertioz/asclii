"""Deux fournisseurs isolés et des réponses SSE fictives. Aucun accès réseau."""

from __future__ import annotations

import io
import json
import os
from datetime import UTC, datetime

import httpx
import pytest
from rich.console import Console

from asclii import main
from asclii.application import App
from asclii.common import ASTRA, Problem, new_child_env
from asclii.meter import measure, rates
from asclii.models import DEEPSEEK, FLASH, PRO, catalog, efforts, model_cache, normalize
from asclii.provider import APIError, DeepSeek, response_body
from asclii.state import Settings
from asclii.ui import UI

TOKEN = "test-ds-local-0123456789"
RESPONSE = {
    "id": "19460ef2-58da-46c5-9510-9e7b04c47e4a",
    "status": "completed",
    "usage": {"input_tokens": 40, "input_tokens_details": {"cached_tokens": 12}, "output_tokens": 7},
    "output": [
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK."}]}
    ],
}


@pytest.fixture
def app(env, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", TOKEN)
    out = io.StringIO()
    ui = UI(env.store.config, interactive=False, console=Console(file=out, width=120, color_system=None))
    a = App(env.store, ui, env.s, client=env.client)
    a.buffer = out
    yield a
    a.close()


def stream(response):
    events = [
        {"type": "response.created", "response": {"status": "in_progress"}},
        {"type": "response.reasoning_text.delta", "delta": "INVISIBLE"},
        {"type": "response.output_text.delta", "delta": "OK."},
        {"type": "response.completed", "response": response},
    ]
    text = ": keep-alive\n\n" + "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)


def test_separate_providers_and_history(app, env):
    app.execute("/teams org_demo proj_demo")
    env.replies.extend([RESPONSE, stream(RESPONSE), RESPONSE])
    app.execute("Information réservée au premier modèle")
    original = app.s
    app.execute("/budget tokens 100")
    app.attachments.append({"type": "text", "text": "attachement confidentiel"})
    app.execute("/provider deepseek")
    assert app.client.key == TOKEN and app.s.model == FLASH
    assert not app.s.turns and not app.attachments
    assert app.s.caps == {"tokens": 100}
    assert app.execute("Analyse les fichiers du projet") == "OK."
    req = env.requests[1]
    assert str(req.url) == "https://api.deepseek.com/responses"
    assert req.headers["authorization"] == "Bearer " + TOKEN
    assert not any(k.startswith("openai") for k in req.headers)
    assert "Information" not in req.content.decode() and "confidentiel" not in req.content.decode()
    assert TOKEN not in app.buffer.getvalue() and "INVISIBLE" not in app.buffer.getvalue()
    assert app.s.last_usage["cached"] == 12 and app.s.last_usage["nanousd"] > 0
    app.execute("/model deepseek-v4-pro max")
    deep = app.s
    assert deep.last == "OK." and deep.effort == "max"
    app.execute("/resume " + original.short)
    assert app.client is env.client and app.s.model == ASTRA
    app.execute("Reprends la première demande")
    assert "Information" in env.requests[2].content.decode()
    assert "Analyse les fichiers" not in env.requests[2].content.decode()
    assert env.requests[2].url.host == "api.openai.com"
    app.execute("/resume " + deep.short)
    assert app.client.provider == "deepseek"
    assert app.s.model == PRO and app.s.last == "OK."


@pytest.mark.parametrize(
    "model,expected",
    [
        ("flash", FLASH),
        ("deepseek/deepseek-flash", FLASH),
        ("DeepSeek V4.1 Flash", FLASH),
        ("deepseek-pro", PRO),
        ("v4-pro", PRO),
    ],
)
def test_aliases_and_effort(model, expected):
    assert normalize(model) == expected
    assert efforts(expected) == ("auto", "none", "low", "high", "max")
    with pytest.raises(Problem):
        normalize("openai/deepseek-flash")


def test_catalog_cache_offline_and_live(app, env):
    client = DeepSeek(transport=env.client.transport)
    assert catalog(client, env.home)[0] == list(DEEPSEEK)
    assert not env.requests
    app.execute("/model flash")
    env.replies.append({"data": [{"id": FLASH}, {"id": PRO}, {"id": "deepseek-future"}]})
    for cmd in ["/models", "/models list", "/models search future", "/model info", "/doctor", "/status"]:
        app.execute(cmd)
    assert len(env.requests) == 1 and str(env.requests[0].url) == "https://api.deepseek.com/models"
    assert "DeepSeek V4.1" in app.buffer.getvalue() and "deepseek-future" in app.buffer.getvalue()
    assert model_cache(env.home, TOKEN, "", "", "deepseek") != model_cache(env.home, TOKEN, "", "")
    assert TOKEN not in (env.home / "config.json").read_text("utf-8")
    assert not any("DEEPSEEK" in k for k in new_child_env())


def test_validated_login_logout_and_failed_switch(app, env, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    monkeypatch.setattr(app.ui, "ask", lambda *args, **kwargs: TOKEN)
    env.replies.extend([httpx.Response(401, json={"error": {"message": TOKEN}}), {"data": [{"id": FLASH}]}])
    with pytest.raises(APIError, match="DeepSeek 401") as err:
        app.execute("/connect deepseek")
    assert TOKEN not in str(err.value)
    assert app.client is env.client and not env.store.vaults["deepseek"].path.exists()
    app.execute("/connect deepseek")
    assert app.client.key == TOKEN and app.client.provider == "deepseek"
    assert len(env.requests) == 2 and all(r.method == "GET" for r in env.requests)
    if os.name == "nt":
        assert TOKEN.encode() not in env.store.vaults["deepseek"].path.read_bytes()
        assert Settings.load(env.home).model == FLASH
    app.execute("/provider openai")
    assert app.client is env.client and app.client.key
    app.execute("/logout deepseek")
    assert not env.store.vaults["deepseek"].path.exists()
    assert app.client.key and not app.clients["deepseek"].key
    assert TOKEN not in app.buffer.getvalue()


def test_deepseek_stateless_tools_and_stream(app, env):
    app.execute("/model flash high")
    (env.root / "a.txt").write_text("parfait", encoding="utf-8")
    reasoning = {
        "type": "reasoning",
        "summary": [],
        "content": [{"type": "reasoning_text", "text": "INVISIBLE"}],
    }
    actions = [
        {
            "type": "function_call",
            "name": "read_file",
            "arguments": json.dumps({"path": "a.txt", "start": 1, "count": 3}),
            "call_id": "action-1",
        },
        {
            "type": "function_call",
            "name": "list_files",
            "arguments": json.dumps({"path": ".", "pattern": ""}),
            "call_id": "action-2",
        },
    ]
    env.replies.extend([stream({**RESPONSE, "output": [reasoning, *actions]}), stream(RESPONSE)])
    assert app.ask("Vérifie le fichier a.txt") == "OK."
    first, second = (json.loads(r.content) for r in env.requests)
    assert first["reasoning"] == {"effort": "high"} and first["stream"]
    assert first["instructions"] and first["tools"]
    assert second["input"][: len(first["input"])] == first["input"]
    assert second["input"][-5:-2] == [reasoning, *actions]
    assert [c["call_id"] for c in second["input"][-2:]] == ["action-1", "action-2"]
    assert "parfait" in second["input"][-2]["output"]
    assert not (
        {
            "store",
            "previous_response_id",
            "include",
            "context_management",
            "prompt_cache_key",
            "service_tier",
        }
        & set(second)
    )
    assert "INVISIBLE" not in str(app.s.turns) + app.buffer.getvalue()
    assert app.s.usage["requests"] == 2


def test_effort_search_images_and_limits(app, env):
    app.execute("/provider deepseek")
    app.execute("/eco on")
    env.replies.extend([RESPONSE, RESPONSE, RESPONSE])
    app.attachments.append(
        {"type": "input_image", "image_url": "data:image/png;base64,QQ==", "name": "x.png"}
    )
    app.execute("/web Regarde cette image")
    first = json.loads(env.requests[0].content)
    assert first["reasoning"] == {"effort": "low"}
    assert first["tools"][-1] == {"type": "deepseek_web_search"}
    assert first["input"][-1]["content"][-1]["type"] == "input_image"
    app.execute("/model deepseek-v4-pro")
    app.execute("/thinking off")
    app.execute("/web Dernières actualités")
    second = json.loads(env.requests[1].content)
    assert second["tools"][-1] == {"type": "web_search"}
    assert second["reasoning"] == {"effort": "none"}
    app.execute("/thinking on")
    app.execute("/quick bref")
    assert "tools" not in json.loads(env.requests[2].content)
    app.attachments.append({"type": "input_image", "image_url": "x", "name": "t.png"})
    with pytest.raises(Problem, match="flash"):
        app.ask("Regarde cette image")
    assert len(env.requests) == 3 and not app.s.pending


@pytest.mark.parametrize(
    "cmd",
    [
        "/teams org_x",
        "/fast on",
        "/daybreak blue",
        "/remote on",
        "/background rien",
        "/persistent on",
        "/effort medium",
        "/window 2h",
        "/image test",
        "/voice chat",
        "/moderate test",
    ],
)
def test_openai_only_options_never_reach_deepseek(app, env, cmd):
    app.execute("/provider deepseek")
    with pytest.raises(Problem):
        app.execute(cmd)
    assert not env.requests and not app.s.pending


def test_wrong_endpoint_cannot_receive_key(env):
    client = DeepSeek(TOKEN, "org", "project", transport=env.client.transport)
    assert "OpenAI-Project" not in client.headers
    with pytest.raises(Problem):
        client.response({"model": ASTRA}, lambda _: None)
    with pytest.raises(Problem):
        client.request("POST", "images/generations")
    with pytest.raises(Problem):
        env.client.response({"model": FLASH}, lambda _: None)
    with pytest.raises(Problem):
        response_body(model=FLASH, instructions="", items=[], tools=[], options={}, previous="resp_test")
    assert not env.requests


def test_peak_and_offpeak_pricing():
    def at(day, hour):
        return datetime(2026, 12, day, hour, tzinfo=UTC).timestamp()

    for h in range(24):
        peak = h in (1, 2, 3, 6, 7, 8, 9)
        assert rates(FLASH, 999999, at=at(15, h)) == ((300, 1200, 6) if peak else (150, 600, 3))
    assert rates(PRO, 10, at=at(19, 2)) == (660, 1980, 22)
    result = measure({**RESPONSE["usage"], "server_tool_use": {"tool_search": 4}}, PRO, at=at(15, 9))
    assert result["web_calls"] == 4 and result["nanousd"] == 28 * 1320 + 12 * 44 + 7 * 3960


def test_cli_provider_with_and_without_override(env, monkeypatch, capsys):
    transport = env.client.transport
    factory = DeepSeek.__init__

    def init(self, key="", *args, **kwargs):
        factory(self, key, *args, transport=transport)

    monkeypatch.setattr(DeepSeek, "__init__", init)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-0000000000")
    monkeypatch.setenv("DEEPSEEK_API_KEY", TOKEN)
    monkeypatch.chdir(env.root)
    env.replies.extend([RESPONSE, RESPONSE])

    def run(*args):
        return main.run(main.parser().parse_intermixed_args(list(args)))

    assert run("-p", "deepseek", "exec", "--quiet", "hello") == 0
    assert run("exec", "-m", "deepseek-v4-pro", "--effort", "max", "réponds") == 0
    assert all(
        r.url.host == "api.deepseek.com" and r.headers["authorization"] == "Bearer " + TOKEN
        for r in env.requests
    )
    assert not (env.home / "config.json").exists()
    for argv in [
        ("-p", "openai", "-m", FLASH),
        ("-p", "deepseek", "--persistent"),
        ("-m", PRO, "--background"),
        ("resume", "--last", "-p", "openai"),
    ]:
        with pytest.raises(Problem):
            run(*argv)
    assert TOKEN not in capsys.readouterr().out


def test_resume_preserves_tool_results_and_rejects_another_provider(app, env):
    app.execute("/provider deepseek")
    (env.root / "t.txt").write_text("première lecture", encoding="utf-8")
    call = {
        "type": "function_call",
        "name": "read_file",
        "call_id": "read-1",
        "arguments": json.dumps({"path": "t.txt", "start": 1, "count": 3}),
    }
    env.replies.extend([{**RESPONSE, "output": [call]}, httpx.Response(429), RESPONSE])
    with pytest.raises(APIError):
        app.ask("Lis le texte")
    assert app.s.pending["stage"] == "send"
    with pytest.raises(Problem, match="attente"):
        app.execute("/provider openai")
    old = env.store.get(app.s.id)
    (env.root / "t.txt").write_text("nouvelle lecture", encoding="utf-8")
    app.switch_session(old)
    assert app.execute("/continue") == "OK."
    assert len(env.requests) == 3 and env.requests[1].content == env.requests[2].content
    assert "première lecture" in env.requests[2].content.decode()
    assert not app.s.pending and app.s.usage["requests"] == 2


def test_long_deepseek_turn_compacts_complete_groups_locally(app, env):
    app.execute("/provider deepseek")
    app.execute("/eco on")
    for i in range(15):
        file = f"item-{i}.txt"
        (env.root / file).write_text((str(i) + " document ") * 600, encoding="utf-8")
        reasoning = {
            "type": "reasoning",
            "content": [{"type": "reasoning_text", "text": "prive " + str(i)}],
        }
        call = {
            "type": "function_call",
            "name": "read_file",
            "call_id": f"id-{i}",
            "arguments": json.dumps({"path": file, "start": 1, "count": 5}),
        }
        env.replies.append({**RESPONSE, "output": [reasoning, call]})
    env.replies.append(RESPONSE)
    app.ask("Examine les quinze documents")
    assert len(env.requests) == 16
    assert app.s.savings["local_folds"] >= 1
    for req in env.requests:
        items = json.loads(req.content)["input"]
        calls = [i["call_id"] for i in items if i.get("type") == "function_call"]
        results = [i["call_id"] for i in items if i.get("type") == "function_call_output"]
        assert calls == results
        assert len(calls) == sum(i.get("type") == "reasoning" for i in items)
    assert "prive" not in app.buffer.getvalue() + str(app.s.turns)


def test_missing_deepseek_key_never_reuses_openai_token(app, env, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    app.execute("/provider deepseek")
    with pytest.raises(Problem, match="DEEPSEEK_API_KEY"):
        app.ask("question")
    assert not app.client.key and not env.requests
    app.execute("/provider openai")
    assert app.client.key == env.client.key
    app.execute("/provider deepseek")
    monkeypatch.chdir(env.root)
    with pytest.raises(Problem, match="Persistent"):
        main.run(main.parser().parse_intermixed_args(["exec", "--persistent", "test"]))
