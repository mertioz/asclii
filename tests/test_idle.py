from __future__ import annotations

from types import SimpleNamespace

import pytest
from prompt_toolkit.key_binding import KeyPress
from prompt_toolkit.keys import Keys

from asclii.application import App
from asclii.garden import PERIOD, frame
from asclii.idle import ActivityInput, Idle
from asclii.palette import THEMES
from asclii.screen import Request, Screen
from asclii.ui import UI, Activity


def test_ten_minutes_between_activities():
    idle = Idle()
    idle.reset(20)
    idle.tick(619.99, True)
    assert not idle.active
    idle.tick(620.1, True)
    assert idle.active
    idle.tick(2255.1, True)
    assert idle.since == 620.1
    idle.tick(2255.2, False)
    assert not idle.active
    idle.tick(2855, True)
    assert not idle.active
    idle.reset(2855)
    idle.tick(3400, True)
    assert not idle.active
    idle.tick(3456, True)
    assert idle.active


@pytest.mark.parametrize("size", [(1, 1), (24, 9), (68, 22), (108, 39), (240, 80)])
@pytest.mark.parametrize("ascii_only", [True, False])
def test_garden_loops_without_text(size, ascii_only):
    def render(t):
        result = frame(*size, t, THEMES["carmin"], ascii_only=ascii_only)
        assert len(result) <= size[1] and all(sum(len(x) for _, x in row) <= size[0] for row in result)
        return "".join(x for row in result for _, x in row)

    frames = [
        render(t) for t in (0, 1.3, 4, 7, 9, 10.5, 13, 16, 19, 21, 23, 26, 29, 30.5, 33, 36, 38, 40, 41.9)
    ]
    assert frames[0] == render(PERIOD * 15)
    if size[1] > 5:
        assert all(f.strip() for f in frames)
        assert len(set(frames)) >= 17
    if ascii_only:
        assert all(f.isascii() for f in frames)
    else:
        assert all(ch == " " or 0x2800 <= ord(ch) <= 0x28FF for f in frames for ch in f)


def test_idle_not_during_work_or_approval(env):
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    screen = Screen(app)
    try:
        assert not screen.available()
        for mode in ("confirm", "ask", "motion", "demo", "pick", "theme"):
            screen.req = Request(mode)
            assert not screen.available()
        screen.req = Request("read")
        assert screen.available()
        screen.ui.activity = Activity("agent", "think", 0)
        assert not screen.available()
        screen.ui.activity = None
        app.s.pending = {"stage": "poll"}
        assert not screen.available()
        app.s.pending = {}
        app.jobs.jobs[1] = SimpleNamespace(process=SimpleNamespace(poll=lambda: None))
        assert not screen.available()
        app.jobs.jobs[1].process.poll = lambda: 0
        assert screen.available()
    finally:
        app.jobs.jobs.clear()
        app.close()


def test_input_resets_on_real_interaction_without_leaking_actions():
    board = SimpleNamespace(idle=Idle(), poke=lambda: None)
    events = ActivityInput(None, board)
    for movement in (
        KeyPress(Keys.Vt100MouseEvent, "\x1b[<35;12;10M"),
        KeyPress(Keys.WindowsMouseEvent, "NONE;MOUSE_MOVE;9;12"),
    ):
        board.idle.since = 1234
        assert not events.filter([movement]) and board.idle.active
    for press in (
        KeyPress(Keys.Vt100MouseEvent, "\x1b[<0;2;8M"),
        KeyPress(Keys.WindowsMouseEvent, "LEFT;MOUSE_DOWN;9;12"),
        KeyPress(Keys.ControlM),
        KeyPress(Keys.ControlD),
        KeyPress(Keys.Escape),
        KeyPress(Keys.Backspace),
    ):
        board.idle.since = 1234
        assert not events.filter([press]) and not board.idle.active
    for press in (KeyPress("é"), KeyPress(Keys.BracketedPaste, "message"), KeyPress("/")):
        board.idle.since = 1234
        assert events.filter([press]) == [press] and not board.idle.active
