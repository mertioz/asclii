"""Contrat des menus, alias et paramètres envoyés, sans requêtes externes."""

import io
import json

import pytest
from prompt_toolkit.document import Document
from rich.console import Console

from asclii.application import App
from asclii.commands import load_commands
from asclii.common import ASTRA, Problem
from asclii.editor import Suggestions
from asclii.models import DEEPSEEK, EFFORTS, MODELS, SNAPSHOTS, VERCEL_FLASH, efforts, model_info
from asclii.provider import response_body
from asclii.ui import UI


@pytest.mark.parametrize(
    "model,expected",
    [
        (ASTRA, "low medium high xhigh max"),
        ("gpt-6.2-sol", "low medium high xhigh max"),
        ("gpt-6.1-terra", "none low medium high xhigh max"),
        ("gpt-5.4-mini", "none low medium high xhigh"),
        ("gpt-5.5-pro-2026-04-23", "medium high xhigh"),
        ("gpt-5-pro", "high"),
        ("gpt-5.3-codex", "low medium high xhigh"),
        ("gpt-5.1", "none low medium high"),
        ("gpt-5", "minimal low medium high"),
        ("gpt-oss-20b", "low medium high"),
        ("gpt-4o", ""),
        ("gpt-4o-2024-08-06", ""),
        ("gpt-5-chat-latest", ""),
        ("unlisted", ""),
        ("gpt-image-1", ""),
        ("gpt-5.3-chat-latest", ""),
        ("deepseek-flash", "none low high max"),
        ("deepseek-v4-pro", "none low high max"),
    ],
)
def test_model_efforts(model, expected):
    assert efforts(model) == ("auto", *expected.split())


def test_each_local_model_and_snapshot_request_contract():
    for model in (*MODELS, *SNAPSHOTS, *DEEPSEEK):
        if model_info(model)["api"] != "responses":
            continue
        for level in EFFORTS:

            def build(model=model, level=level):
                return response_body(
                    model=model, tools=[], instructions="", items=[], options={"effort": level}
                )

            if level not in efforts(model):
                with pytest.raises(Problem):
                    build()
                continue
            body = build()
            assert body.get("reasoning", {}).get("effort", "auto") == level
            if level == "auto":
                assert "reasoning" not in body


@pytest.mark.parametrize("model", [ASTRA, "gpt-5.4-pro", "gpt-5", "gpt-4.1", "deepseek-v4-pro"])
def test_menu_and_alias_agree(env, model, monkeypatch):
    ui = UI(env.store.config, interactive=True, console=Console(file=io.StringIO()))
    app = App(env.store, ui, env.s, client=env.client)
    try:
        app.execute("/model " + model)
        expected = efforts(model)
        menus = []

        def pick(title, rows, *, selected):
            menus.append(tuple(k for k, _ in rows))
            return rows[-1][0]

        monkeypatch.setattr(ui, "pick", pick)
        for cmd in ("/effort", "/variant"):
            app.execute(cmd)
            assert app.s.effort == expected[-1]
            assert (
                tuple(c.text for c in Suggestions(app).get_completions(Document(cmd + " "), None))
                == expected
            )
            assert not menus if len(expected) == 1 else menus[-1] == expected
        bad = next(v for v in EFFORTS if v not in expected)
        for cmd in ("/effort ", "/variant ", "/model " + model + " ", "/config effort "):
            with pytest.raises(Problem):
                app.execute(cmd + bad)
            assert app.s.effort == expected[-1]
        app.execute("/model gpt-4o")
        assert app.s.effort == "auto"
    finally:
        app.close()


def test_filtered_alias_duplicates_and_removed_names(env):
    reg = load_commands()
    assert reg.lookup["effort"] is reg.lookup["variant"]
    assert reg.lookup["effort"].aliases == ("variant",)
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    try:
        for name in (
            "think",
            "reasoning",
            "variants",
            "thinking",
            "toggle-thinking",
            "agents",
            "app",
            "apps",
            "experimental",
            "mode",
            "auto-approve",
            "sandbox",
            "setup-default-sandbox",
            "caffeinate",
        ):
            assert name not in reg.lookup
            with pytest.raises(Problem):
                app.execute("/" + name)
        for term in ("", "mo", "model", "var", "th", "the", "theme", "co", "effort"):
            choices = [reg.canonical(k) for k, _ in reg.suggestions(app, term)]
            assert len(choices) == len(set(choices))
        assert not env.requests
    finally:
        app.close()


def test_dynamic_vercel_levels_eco_and_cache(env, monkeypatch):
    from asclii.models import catalog
    from asclii.provider import Vercel

    monkeypatch.setenv("AI_GATEWAY_API_KEY", "test-fake-local-123456")

    def row(suffix, values):
        return {
            "id": "deepseek/deepseek-v4.1-flash" + suffix,
            "model_eligibility": {"status": "eligible", "evaluated_runtime": "http"},
            "reasoning_options": [{"type": "effort", "values": values}],
        }

    payload = {
        "request_context_availability": {"http": {"status": "available"}},
        "data": [
            row("", ["low", "high", "max", "none"]),
            row("-1017", ["medium", "high", "unknown"]),
            row("-1214", []),
        ],
    }
    env.replies.extend([{"token_pass": {}}, payload])
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO()))
    app = App(env.store, ui, env.s, client=env.client)
    try:
        app.execute("/provider vercel")
        assert efforts(VERCEL_FLASH, app.client) == ("auto", "none", "low", "high", "max")
        app.execute("/model " + VERCEL_FLASH + "-1017")
        app.execute("/eco on")
        assert efforts(app.s.model, app.client) == ("auto", "medium", "high")
        with pytest.raises(Problem):
            app.execute("/variant low")
        app.execute("/variant medium")
        env.replies.append({"status": "completed", "output_text": "OK"})
        app.ask("Salut")
        assert json.loads(env.requests[-1].content)["reasoning"]["effort"] == "medium"
        app.execute("/model " + VERCEL_FLASH + "-1214")
        assert efforts(app.s.model, app.client) == ("auto",)
        env.replies.append({"status": "completed", "output_text": "OK"})
        app.ask("Salut")
        assert "reasoning" not in json.loads(env.requests[-1].content)
        cached = Vercel(app.client.key, transport=env.client.transport)
        catalog(cached, env.home, refresh=False)
        assert efforts(VERCEL_FLASH + "-1017", cached) == ("auto", "medium", "high")
        assert len(env.requests) == 4
    finally:
        app.close()
