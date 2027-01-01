from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.keys import Keys
from rich.console import Console

from asclii import views
from asclii.application import App
from asclii.context_display import ContextDisplay, context_display
from asclii.editor import Suggestions
from asclii.models import VERCEL_FLASH
from asclii.screen import Request, Screen
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, plain=True, console=Console(file=io.StringIO(), width=150))
    a = App(env.store, ui, env.s, client=env.client)
    yield a
    a.close()


def test_gauge_uses_last_input_only_not_totals(app, env):
    s = app.s
    s.model = VERCEL_FLASH + "-1214"
    s.account({"input_tokens": 800000, "output_tokens": 5000})
    s.account(
        {"input_tokens": 30661, "output_tokens": 231, "input_tokens_details": {"cached_tokens": 12000}}
    )
    s.child_usage["other"] = {"input": 200000, "output": 350}
    assert context_display(s).details() == "30 661 / 1 048 576 tokens · 2,92 %"
    assert context_display(s).bar(24) == ("▊", "░" * 23)
    app.cfg.statusline = "context"
    row = views.footer(app, app.ui.palette, 100)
    assert "".join(t for _, t in row) == "▊" + "░" * 23
    app.saved()
    assert context_display(env.store.get(s.id)) == context_display(s)
    app.execute("/status")
    output = app.ui.console.file.getvalue()
    assert "30 661 / 1 048 576 tokens · 2,92 %" in output
    assert "Tokens cumulés" in output and not env.requests


def test_new_empty_unknown_overflow_and_missing_usage(app):
    assert context_display(app.s).used == 0
    app.s.account(None)
    assert context_display(app.s).used is None
    app.s.account({"prompt_tokens": 140, "completion_tokens": 12})
    assert context_display(app.s).used == 140
    app.s.model = "unknown-model"
    assert context_display(app.s) == ContextDisplay(None, None)
    app.s.account({"input_tokens": 20, "output_tokens": 0})
    assert context_display(app.s).details() == "20 / — tokens · capacité inconnue"
    assert ContextDisplay(80, 40).bar(5) == ("█████", "")
    assert ContextDisplay(50, 100).bar(10, True) == ("#####", "-----")
    assert ContextDisplay(1, 1048576).bar(8)[0] == "▏"


@pytest.mark.parametrize("width", [1, 6, 16, 30, 65, 112])
def test_gauge_visible_in_idle_and_working_footer(app, width):
    board = Screen(app)
    board.buffer = Buffer()
    board.req = Request("read")
    board.host.s.account({"input_tokens": 25, "output_tokens": 10})
    for mode in ("read", "work"):
        board.req = Request("read") if mode == "read" else None
        board.inbox = "live" if mode == "work" else None
        line = board.footer(width, 2)[0]
        text = "".join(v for _, v in line)
        assert views.cells(line) <= width
        assert "▏" in text and " tok" not in text and "%" not in text
    app.cfg.statusline = "off"
    assert board.footer(width, 2) == [[], []]


def test_arrow_profiles_and_draft(app):
    board = Screen(app)
    board.req = Request("read")
    board.buffer = Buffer()
    board.suggest = Suggestions(app)
    app.ext.agents["profil-local"] = ("Autre", "Profil de test", False)
    board.buffer.insert_text("texte inchangé")

    def arrow(key):
        bindings = board._bindings().get_bindings_for_keys((key,))
        bindings[-1].handler(SimpleNamespace(key_sequence=[SimpleNamespace(key=key)]))

    seen = set()
    for _ in range(len(app.ext.agents)):
        arrow(Keys.Down)
        seen.add(app.s.agent)
    assert seen == set(app.ext.agents) and app.s.agent == "code"
    arrow(Keys.Up)
    assert app.s.agent == "profil-local" and board.buffer.text == "texte inchangé"
    board.buffer.text = "/mo"
    arrow(Keys.Down)
    assert board.highlight == 0 and app.s.agent == "profil-local"
    board.buffer.text = "a\nb"
    arrow(Keys.Up)
    assert app.s.agent == "profil-local"
