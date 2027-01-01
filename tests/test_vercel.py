"""Parcours Vercel sans clé réelle, sans requête externe et sans trousseau utilisateur."""

from __future__ import annotations

import io
import json
import sys
from types import SimpleNamespace

import httpx
import pytest
from rich.console import Console

from asclii import main
from asclii.application import App
from asclii.common import Problem, new_child_env, redact
from asclii.extensions import MCP
from asclii.models import VERCEL_FLASH, VERCEL_PRO, normalize
from asclii.provider import APIError, Vercel
from asclii.state import Vault
from asclii.ui import UI

KEY = "vck_dummy_1234567890123456789"
LIST = {
    "request_context_availability": {"http": {"status": "available"}},
    "data": [
        {
            "id": name,
            "reasoning_options": [{"type": "effort", "values": ["none", "low", "high", "max"]}],
            "model_eligibility": {"status": "eligible", "evaluated_runtime": "http"},
        }
        for name in [
            "deepseek/deepseek-v4-pro",
            "openai/gpt-other",
            "deepseek/deepseek-v4.1-flash",
            "deepseek/deepseek-v4-flash-0731",
            "deepseek/unexpected",
        ]
    ],
}
DONE = {
    "status": "completed",
    "model": "deepseek/deepseek-v4-pro",
    "output_text": "Bravo",
    "usage": {"input_tokens": 70, "output_tokens": 9},
}


@pytest.fixture
def app(env):
    buf = io.StringIO()
    ui = UI(env.store.config, interactive=False, console=Console(file=buf, width=120, color_system=None))
    a = App(env.store, ui, env.s, client=env.client)
    a.buf = buf
    yield a
    a.close()


def test_masked_login_and_catalog(app, env, monkeypatch):
    def ask(label, *, secret):
        assert secret
        return KEY

    monkeypatch.setattr(app.ui, "ask", ask)
    env.replies.extend([httpx.Response(401, json={"error": {"message": KEY}}), {"balance": "1"}, LIST])
    with pytest.raises(APIError, match="401"):
        app.execute("/connect vercel session")
    assert app.client is env.client
    app.execute("/connect vercel session")
    assert app.client.key == KEY and app.s.model == VERCEL_FLASH
    assert set(app.models_seen) == {VERCEL_FLASH, VERCEL_PRO, "vercel/deepseek-v4-flash-0731"}
    for cmd in ("/models list", "/models search pro", "/model info", "/status", "/profile", "/doctor"):
        app.execute(cmd)
    assert [r.url.path for r in env.requests] == ["/v1/credits", "/v1/credits", "/v1/models"]
    assert all(r.method == "GET" and r.url.host == "ai-gateway.vercel.sh" for r in env.requests)
    assert KEY not in app.buf.getvalue() and KEY not in redact(KEY)
    assert not env.store.vaults["vercel"].marker.exists()
    assert all(KEY not in f.read_text() for f in env.home.rglob("*.json"))
    app.execute("/logout vercel")
    assert not app.client.key
    with pytest.raises(Problem, match="AI_GATEWAY_API_KEY"):
        app.ask("Salut")


def test_vercel_tools_stream_and_history(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek-private")
    app.execute("/teams org_test proj_test")
    env.replies.append(DONE)
    app.ask("Premier échange confidentiel")
    old = app.s
    env.replies.extend([{"balance": "1"}, LIST])
    app.execute("/provider vercel")
    app.execute("/model deepseek/deepseek-v4-pro high")
    assert app.s.model == VERCEL_PRO
    (env.root / "file.txt").write_text("contenu local")
    action = {
        "type": "function_call",
        "name": "read_file",
        "call_id": "id-a",
        "arguments": json.dumps({"path": "file.txt", "start": 1, "count": 2}),
    }
    event = {"type": "response.completed", "response": DONE}
    env.replies.extend(
        [
            {"status": "completed", "output": [action]},
            httpx.Response(
                200,
                text="data: " + json.dumps(event) + "\n\n",
                headers={"content-type": "text/event-stream"},
            ),
        ]
    )
    assert app.ask("Lis le texte du fichier") == "Bravo"
    for r in env.requests[3:]:
        assert str(r.url) == "https://ai-gateway.vercel.sh/v1/responses"
        assert r.headers["authorization"] == "Bearer " + KEY
        assert not any(k.startswith("openai-") for k in r.headers)
        assert "confidentiel" not in r.content.decode()
        body = json.loads(r.content)
        assert body["model"] == "deepseek/deepseek-v4-pro" and body["stream"]
        assert body["reasoning"] == {"effort": "high"} and body["tools"]
        assert not {"store", "previous_response_id", "prompt_cache_key", "service_tier"} & set(body)
    assert "contenu local" in body["input"][-1]["output"]
    assert app.s.last_usage["unpriced"] and not app.s.last_usage["nanousd"]
    current = app.s
    app.execute("/resume " + old.short)
    assert app.client is env.client
    app.execute("/resume " + current.short)
    assert app.client.provider == "vercel"
    app.execute("/model flash")
    assert app.s.model == VERCEL_FLASH
    app.execute("/provider deepseek")
    assert app.client.key == "deepseek-private"
    assert "AI_GATEWAY_API_KEY" not in new_child_env()
    assert KEY not in app.buf.getvalue()


def test_reject_incompatible_routes(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    env.replies.extend([{"balance": "1"}, LIST])
    app.execute("/provider vercel")
    for cmd in ["/web actualités", "/fast on", "/background travail", "/image chat", "/teams org_x"]:
        with pytest.raises(Problem):
            app.execute(cmd)
    with pytest.raises(Problem):
        app.client.request("POST", "images/generations")
    with pytest.raises(Problem):
        app.client.response({"model": "deepseek-flash"}, lambda _: None)
    with pytest.raises(Problem):
        MCP("demo", {"url": "https://example.com/mcp", "token_env": "AI_GATEWAY_API_KEY"}, env.root)
    assert all(r.method == "GET" for r in env.requests) and not app.s.pending


@pytest.mark.skipif(sys.platform != "linux", reason="Secret Service Linux")
def test_linux_keyring(env, monkeypatch):
    saved = {}

    def fake(args, **kw):
        assert KEY not in str(args) and KEY not in str(kw["env"])
        if args[1] == "store":
            saved[args[-1]] = kw["input"]
        if args[1] == "clear":
            del saved[args[-1]]
        return SimpleNamespace(stdout=saved.get(args[-1], b""))

    monkeypatch.setattr("asclii.state.subprocess.run", fake)
    vault = Vault(env.home, "vercel")
    vault.save(KEY)
    assert KEY.encode() not in vault.marker.read_bytes()
    restored = Vault(env.home, "vercel")
    assert restored.get() == KEY
    assert restored.source() == "trousseau Linux"
    restored.forget()
    assert not saved and not restored.marker.exists()


def test_cli_vercel(env, monkeypatch, capsys):
    init = Vercel.__init__

    def mock(self, key="", **kwargs):
        init(self, key, transport=env.client.transport)

    monkeypatch.setattr(Vercel, "__init__", mock)
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    monkeypatch.chdir(env.root)
    env.replies.extend([{"balance": "1"}, LIST, DONE, DONE])
    for args in [
        "doctor -p vercel --online",
        "-p vercel -m deepseek-v4-pro quick salut",
        "-m vercel/deepseek-v4-pro exec bonjour",
    ]:
        assert main.run(main.parser().parse_intermixed_args(args.split())) == 0
    assert all(r.url.host == "ai-gateway.vercel.sh" for r in env.requests)
    assert KEY not in capsys.readouterr().out
    assert normalize("deepseek-v4-pro") == "deepseek-v4-pro"
    assert normalize("vercel/deepseek/deepseek-v4-pro") == VERCEL_PRO
    with pytest.raises(Problem):
        normalize("vercel/openai/gpt-4o")


def annotated(model, status="eligible", reason=None):
    return {
        "id": model.replace("vercel/", "deepseek/"),
        "reasoning_options": [{"type": "effort", "values": ["none", "low", "high", "max"]}],
        "model_eligibility": {"evaluated_runtime": "http", "status": status, "reason": reason},
    }


FAST = VERCEL_FLASH + "-fast"
PASS = {
    "request_context_availability": {"http": {"status": "available"}},
    "data": [
        annotated(VERCEL_FLASH),
        annotated(VERCEL_FLASH + "-1017"),
        annotated(VERCEL_FLASH + "-1214"),
        annotated(FAST, "ineligible", "token_pass_key_scope"),
        annotated(VERCEL_PRO, "ineligible", "token_pass_key_scope"),
        annotated(VERCEL_FLASH + "-1214-ultrafast", "unknown"),
    ],
}


def test_token_pass_enforced_on_every_path(app, env, monkeypatch):
    from prompt_toolkit.document import Document

    from asclii.editor import Suggestions
    from asclii.models import catalog

    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    env.replies.extend([{"token_pass": {"remaining": "5"}}, PASS])
    app.execute("/provider vercel")
    assert env.requests[1].url.params["include_availability"] == "true"
    for cmd in ("/models list", "/models all", "/models cache", "/profile", "/doctor", "/status"):
        app.execute(cmd)
    assert "Clé limitée au Token Pass" in app.buf.getvalue()
    assert FAST not in app.buf.getvalue() and VERCEL_PRO not in app.buf.getvalue()
    app.cfg.recent_models = [FAST]
    choices = [v.text for v in Suggestions(app).get_completions(Document("/model "), None)]
    assert set(choices) == {VERCEL_FLASH, VERCEL_FLASH + "-1017", VERCEL_FLASH + "-1214"}
    for m in (FAST, "deepseek-v4.1-flash-fast", "pro", "deepseek/deepseek-v4.1-flash-1214-ultrafast"):
        with pytest.raises(Problem, match="Token Pass"):
            app.execute("/model " + m)
        assert app.s.model == VERCEL_FLASH
    with pytest.raises(Problem, match="Token Pass"):
        app.client.response({"model": FAST}, lambda _: None)
    app.s.model = FAST
    with pytest.raises(Problem, match="Token Pass"):
        app.ask("essai ancien fil")
    assert not app.s.pending
    assert len(env.requests) == 2 and all(r.method == "GET" for r in env.requests)
    second = Vercel(KEY, transport=env.client.transport)
    assert catalog(second, env.home, refresh=False)[0] == list(app.client.access().ids)
    assert len(env.requests) == 2
    second.key = "another-standard-key-123"
    env.replies.extend([{"token_pass": {"remaining": "5"}}, LIST])
    assert VERCEL_PRO in catalog(second, env.home, refresh=False)[0]
    assert second.access().scope == "standard"
    assert "abonnement Token Pass actif" in second.access().label
    second.close()


def test_no_public_fallback_or_cached_grants_on_refresh_failure(env):
    from asclii.models import catalog

    c = Vercel(KEY, transport=env.client.transport)
    env.replies.extend([{}, LIST, {}, {"data": [{"id": "deepseek/deepseek-v4.1-flash-fast"}]}])
    assert catalog(c, env.home)[0]
    with pytest.raises(Problem, match="disponibilité HTTP"):
        catalog(c, env.home)
    assert c.access(local=True) is None
    env.replies.extend([{}, {**PASS, "data": [annotated(FAST, "unknown")]}])
    with pytest.raises(Problem, match="aucun modèle"):
        c.response({"model": FAST}, lambda _: None)
    assert all(r.method == "GET" for r in env.requests)


def test_vercel_routing_metadata_and_history(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    payload = {
        **DONE,
        "model": "deepseek/deepseek-v4.1-flash",
        "provider_metadata": {
            "gateway": {
                "generationId": "gen_123",
                "routing": {
                    "finalProvider": "token-pass",
                    "canonicalSlug": "deepseek/deepseek-v4.1-flash",
                    "modelAttempts": [
                        {"canonicalSlug": "ignored", "success": False, "error": KEY},
                        {"canonicalSlug": "deepseek/deepseek-v4.1-flash-1214", "success": True},
                    ],
                },
            }
        },
    }
    event = {"type": "response.completed", "response": payload}
    env.replies.extend(
        [
            {"token_pass": {}},
            PASS,
            httpx.Response(
                200,
                text="data: " + json.dumps(event) + "\n\n",
                headers={"content-type": "text/event-stream"},
            ),
            {"status": "completed", "output_text": "OK"},
        ]
    )
    app.execute("/provider vercel")
    assert app.ask("Réponds.") == "Bravo"
    route = env.store.get(app.s.id).turns[-1]["routes"][0]
    assert route["requested"] == "deepseek/deepseek-v4.1-flash"
    assert route["routed"].endswith("-1214") and route["provider"] == "token-pass"
    assert route["generation_id"] == "gen_123" and KEY not in str(route)
    assert "Modèle différent" in app.buf.getvalue()
    assert app.ask("encore") == "OK"
    for cmd in ("/usage last", "/status", "/timeline 1"):
        app.execute(cmd)
    text = app.buf.getvalue()
    assert "Modèle servi non confirmé" in text and "gen_123" in text
    assert b"gen_123" not in env.requests[-1].content
    assert KEY not in text


def test_token_pass_cli_manual_override(env, monkeypatch, capsys):
    init = Vercel.__init__

    def mock(self, key="", **kwargs):
        init(self, key, transport=env.client.transport)

    monkeypatch.setattr(Vercel, "__init__", mock)
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    monkeypatch.chdir(env.root)
    env.replies.extend([{"token_pass": {}}, PASS])
    opt = main.parser().parse_intermixed_args(["-p", "vercel", "-m", FAST, "exec", "test"])
    assert main.run(opt) == 1
    assert "Token Pass" in capsys.readouterr().out
    assert len(env.requests) == 2 and all(r.method == "GET" for r in env.requests)


def test_unknown_key_scope_and_ambiguous_permissions():
    from asclii.vercel import Access

    account = {"token_pass": {"remaining": "4.90"}}
    catalog = {**PASS, "data": [annotated(VERCEL_FLASH), annotated(FAST, "unknown")]}
    access = Access.parse(catalog, account)
    assert access.scope == "unknown" and access.ids == (VERCEL_FLASH,)
    assert "non confirmée" in access.label
    with pytest.raises(Problem, match="disponibilité HTTP"):
        Access.parse({**catalog, "request_context_availability": {"http": {"status": "unknown"}}}, account)
    # Une autorisation contradictoire ne doit pas élargir une clé explicitement limitée.
    limited = Access.parse({**PASS, "data": [*PASS["data"], annotated(FAST)]}, account)
    assert FAST not in limited.ids and limited.scope == "token-pass"
    with pytest.raises(ValueError):
        Access.from_cache({"ids": [FAST], "scope": "token-pass", "subscription": True})


def test_reconnect_old_fast_selection_and_old_timeline(app, env, monkeypatch):
    monkeypatch.setattr(app.ui, "ask", lambda *a, **kw: KEY)
    app.cfg.recent_models = [FAST]
    env.replies.extend([{"token_pass": {}}, PASS])
    app.execute("/connect vercel session")
    assert app.s.model == VERCEL_FLASH
    assert "Clé limitée au Token Pass" in app.buf.getvalue()
    app.s.turns.append({"user": "avant", "assistant": "hier", "model": FAST})
    app.execute("/timeline 1")
    assert "Modèle servi non confirmé" in app.buf.getvalue()
    assert len(env.requests) == 2


def test_cli_route_json(env, monkeypatch, capsys):
    init = Vercel.__init__

    def mock(self, key="", **kwargs):
        init(self, key, transport=env.client.transport)

    monkeypatch.setattr(Vercel, "__init__", mock)
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    monkeypatch.chdir(env.root)
    env.replies.extend(
        [
            {"token_pass": {}},
            PASS,
            {
                **DONE,
                "model": "deepseek/deepseek-v4.1-flash",
                "provider_metadata": {
                    "gateway": {
                        "routing": {
                            "finalProvider": "token-pass",
                            "canonicalSlug": "deepseek/deepseek-v4.1-flash",
                        }
                    }
                },
            },
        ]
    )
    opt = main.parser().parse_intermixed_args(["-p", "vercel", "--json", "exec", "test"])
    assert main.run(opt) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    route = next(e for e in events if e["type"] == "vercel_route")
    assert route["provider"] == "token-pass" and route["routed"] == route["requested"]
    assert events[-1]["routes"][0]["provider"] == "token-pass"


def test_vercel_key_meter_actual_cost_and_separate_team_balance(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    prices = {"gatewayCost": "0.000026", "cost": "0.000025", "marketCost": "1", "surchargeCost": "0.000001"}
    credits = {"token_pass": {"granted": "5", "remaining": "4.999971155"}}
    env.replies.extend([credits, PASS, {**DONE, "provider_metadata": {"gateway": prices}}, credits])
    app.execute("/provider vercel")
    app.ask("test")
    app.execute("/usage key")
    totals, old = env.store.key_usage_index()
    assert not old
    u = totals[app.client.usage_id]
    assert u["nanousd"] == 26000 and u["unpriced"] == 0 and u["input"] + u["output"] == 79
    assert env.requests[-1].url.path == "/v1/credits" and env.requests[-1].method == "GET"
    text = app.buf.getvalue()
    for part in ["0,000026 $", "0,000028845 $", "4,999971155 $", "5,00 $"]:
        assert part in text
    assert KEY not in text
    app.execute("/logout")
    app.execute("/usage key " + next(iter(totals)))
    assert len(env.requests) == 4


def test_key_meter_missing_prices_and_credits_offline(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    env.replies.extend([{"token_pass": {}}, PASS, DONE, httpx.Response(503)])
    app.execute("/provider vercel")
    app.ask("test")
    app.execute("/cost key")
    assert "Solde Vercel inaccessible" in app.buf.getvalue()
    assert "indisponible" in app.buf.getvalue()
    assert app.s.last_usage["unpriced"] == 1


def test_vercel_amounts_are_not_guessed():
    from asclii.vercel import gateway_cost, pass_balance

    for raw, expected in [
        ({"cost": "0.000028845"}, 28845),
        ({"marketCost": "1"}, None),
        ({"cost": "0.001", "surchargeCost": "0.0002"}, 1200000),
        ({"gatewayCost": "0"}, 0),
        ({"cost": "NaN"}, None),
        ({"cost": "-1"}, None),
    ]:
        assert gateway_cost({"provider_metadata": {"gateway": raw}}) == expected
    assert pass_balance({"token_pass": {"remaining": None, "granted": "5"}}) is None


def test_flash_1214_continues_past_50_without_repeated_route_notice(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    env.replies.extend([{"token_pass": {}}, PASS])
    app.execute("/provider vercel")
    app.execute("/model " + VERCEL_FLASH + "-1214")
    slug = "deepseek/deepseek-v4.1-flash-1214"
    for index in range(53):
        routing = {"canonicalSlug": slug, "finalProvider": "token-pass"}
        gateway = {"generationId": f"gen_{index}", "routing": routing}
        result = {
            "status": "completed",
            "model": "DeepSeek-V4.1-Flash-1214" if index % 2 == 0 else slug,
            "provider_metadata": {"gateway": gateway},
        }
        if index < 52:
            result["output"] = [
                {
                    "type": "function_call",
                    "name": "update_plan",
                    "call_id": f"step_{index}",
                    "arguments": json.dumps({"progress": f"Étape {index}"}),
                }
            ]
        else:
            result["output_text"] = "Fini"
        env.replies.append(result)
    assert app.ask("Effectue les étapes.") == "Fini"
    assert not app.s.pending
    assert "Modèle différent" not in app.buf.getvalue()
    assert app.buf.getvalue().count("Fournisseur final") == 1
    routes = env.store.get(app.s.id).turns[-1]["routes"]
    assert len(routes) == 53 and routes[-1]["generation_id"] == "gen_52"
    assert routes[0]["reported"] == "DeepSeek-V4.1-Flash-1214"


def test_real_reported_change_still_warns(app, env, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", KEY)
    env.replies.extend([{"token_pass": {}}, PASS])
    app.execute("/provider vercel")
    app.execute("/model " + VERCEL_FLASH + "-1214")
    route = {"canonicalSlug": "deepseek/deepseek-v4.1-flash-1214", "finalProvider": "token-pass"}
    env.replies.append(
        {**DONE, "model": "DeepSeek-V4.1-Flash-1017", "provider_metadata": {"gateway": {"routing": route}}}
    )
    assert app.ask("Réponds.") == "Bravo"
    assert "Modèle différent" in app.buf.getvalue()
