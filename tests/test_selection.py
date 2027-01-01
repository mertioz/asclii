"""Sélection locale dans le fil et le composeur, sans toucher au presse-papiers du bureau."""

import time
from types import SimpleNamespace

import pytest
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.data_structures import Point
from prompt_toolkit.key_binding import KeyPress
from prompt_toolkit.keys import Keys
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType

from asclii import screen
from asclii.application import App
from asclii.common import Problem
from asclii.idle import ActivityInput
from asclii.screen import Pane, Request, Screen, Selection
from asclii.ui import UI, Activity


@pytest.fixture
def board(env, monkeypatch):
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    board = Screen(app)
    board.buffer = Buffer()
    board.copied = []
    monkeypatch.setattr(screen, "clipboard", board.copied.append)
    yield board
    app.close()


def mouse(pane, event, x, y, button=MouseButton.LEFT):
    pane.mouse_handler(MouseEvent(Point(x, y), event, button, frozenset()))


def text(line):
    return "".join(part for _, part in line)


def shortcut(board, *keys):
    bindings = board._bindings().get_bindings_for_keys(keys)
    next(b for b in reversed(bindings) if b.filter()).handler(None)


def test_drag_messages_in_reverse_excludes_margins_and_preserves_input(board):
    board.req = Request("read")
    board.host.cfg.timestamps = True
    board.buffer.text = "mon brouillon"
    board.add("tool_result", "Préfixe été\n  deuxième\nfin du texte")
    pane = Pane(board)
    pane.create_content(110, 30)
    first = next(i for i, row in enumerate(pane.rows) if "Préfixe" in text(row))
    start = text(pane.rows[first]).index("été")
    end = text(pane.rows[first + 2]).index("fin") + 2
    mouse(pane, MouseEventType.MOUSE_DOWN, end, first + 2)
    mouse(pane, MouseEventType.MOUSE_MOVE, start, first)
    marked = pane.create_content(110, 30).get_line(first)
    assert any("reverse" in style and part == "été" for style, part in marked)
    mouse(pane, MouseEventType.MOUSE_UP, start, first)
    assert "Ctrl+Shift+C" in text(board.footer(110, 2)[0])
    shortcut(board, Keys.Escape, *"[99;6u")
    assert board.copied == ["été\n  deuxième\nfin"]
    assert board.buffer.text == "mon brouillon" and not board.has_selection()
    shortcut(board, Keys.ControlC)
    assert not board.buffer.text


def test_select_during_output_never_interrupts_worker(board, monkeypatch):
    interrupted = []
    monkeypatch.setattr(screen._thread, "interrupt_main", lambda: interrupted.append(True))
    board._action = True
    board.extended_keys = True
    board.ui.activity = Activity("réponse", "speak", time.monotonic(), text="Partie stable")
    pane = Pane(board)
    pane.create_content(96, 24)
    index = next(i for i, row in enumerate(pane.rows) if "stable" in text(row))
    start = text(pane.rows[index]).index("stable")
    mouse(pane, MouseEventType.MOUSE_DOWN, start, index)
    board.ui.activity.text = "Le texte évolue"
    mouse(pane, MouseEventType.MOUSE_UP, start + 6, index)
    assert "stable" in text(pane.create_content(96, 24).get_line(index))
    shortcut(board, Keys.Escape, *"[99;5u")
    assert not board.copied and not interrupted and board.has_selection()
    shortcut(board, Keys.Escape, *"[99;6u")
    assert board.copied == ["stable"] and not interrupted
    pane.create_content(96, 24)
    assert any("évolue" in text(row) for row in pane.rows)
    shortcut(board, Keys.Escape, *"[99;6u")
    assert not interrupted
    shortcut(board, Keys.ControlC)
    assert interrupted == [True]


def test_selection_in_draft_and_secret_prompt(board):
    board.req = Request("read")
    board.buffer.insert_text("texte à garder")
    board.buffer.cursor_position = 0
    board.buffer.start_selection()
    board.buffer.cursor_position = 5
    shortcut(board, Keys.Escape, *"[99;6u")
    assert board.buffer.text == "texte à garder" and board.copied == ["texte"]
    board.req = Request("ask", secret=True)
    board.buffer.start_selection()
    board.buffer.cursor_position = 0
    board.copy_selection()
    assert board.copied == ["texte"]


def test_clipboard_failure_keeps_selection_and_escape_cancels(board, monkeypatch):
    def fail(_):
        raise Problem("indisponible")

    monkeypatch.setattr(screen, "clipboard", fail)
    board.req = Request("read")
    board.selection = Selection([[("class:message", "texte")]], (0, 0), (0, 4))
    shortcut(board, Keys.Escape, *"[99;6u")
    assert board.has_selection() and "indisponible" in text(board.footer(90, 2)[0])
    shortcut(board, Keys.Escape)
    assert not board.has_selection()


def test_selection_handles_styles_and_combining_marks():
    rows = [[("class:message", "漢字"), ("bold class:message", " e\u0301té")]]
    marked, value = Selection(rows, (0, 1), (0, 3)).render()
    assert value == "字 e\u0301"
    assert text(marked[0]) == text(rows[0])


def test_idle_filter_preserves_drag_events(board):
    events = ActivityInput(None, board)
    drag = [
        KeyPress(Keys.Vt100MouseEvent, "\x1b[<32;13;11M"),
        KeyPress(Keys.WindowsMouseEvent, "LEFT;MOUSE_MOVE;9;12"),
    ]
    assert events.filter(drag) == drag


def test_konsole_distinguishes_copy_and_interrupt_only_while_needed(board):
    sent = []
    output = SimpleNamespace(write_raw=sent.append, flush=lambda: None)
    app = SimpleNamespace(is_done=False, output=output)
    board.req = Request("confirm")
    board._keyboard_mode(app)
    assert not sent
    board.req = Request("read")
    board._keyboard_mode(app)
    assert sent == ["\x1b[>1u"]
    board.selection = Selection([[("class:message", "texte")]], (0, 0), (0, 4))
    board._keyboard_mode(app)
    board._keyboard_mode(app)
    assert sent == ["\x1b[>1u"]
    shortcut(board, Keys.Escape, *"[99;6u")
    assert board.copied == ["texte"]
    board.req = Request("confirm")
    board._keyboard_mode(app)
    assert sent == ["\x1b[>1u", "\x1b[<u"]
    board.req = None
    board._keyboard_mode(app)
    app.is_done = True
    board._keyboard_mode(app)
    assert sent == ["\x1b[>1u", "\x1b[<u"] * 2


@pytest.mark.parametrize("sequence", ["[99;6u", "[67;6u", "[27;6;99~", "[27;6;67~", ""])
def test_shift_copy_encodings(board, sequence):
    board.selection = Selection([[("class:message", "texte")]], (0, 0), (0, 4))
    if sequence:
        shortcut(board, Keys.Escape, *sequence)
    else:
        shortcut(board, Keys.ControlC)
    assert board.copied == ["texte"]


def test_konsole_preserves_draft_and_regular_control_keys(board, monkeypatch):
    monkeypatch.setenv("KONSOLE_VERSION", "261200")
    board.req = Request("read")
    board.buffer.insert_text("brouillon")
    shortcut(board, Keys.Escape, *"[99;6u")
    assert board.buffer.text == "brouillon" and not board.copied
    presses = []
    processor = SimpleNamespace(feed=lambda press, first: presses.insert(0, press.key))
    event = SimpleNamespace(app=SimpleNamespace(key_processor=processor))
    keys = board._bindings()
    for seq in ("[111;5u", "[98;3u"):
        keys.get_bindings_for_keys((Keys.Escape, *seq))[-1].handler(event)
    assert presses == [Keys.Escape, "b", Keys.ControlO]
