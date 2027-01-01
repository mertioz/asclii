"""Écran interactif de PowerShell.

Une seule application prompt_toolkit possède la console. L'agent garde son
thread et ses appels synchrones. Une requête de saisie ouvre un seul champ,
avec son propre historique et ses propres raccourcis.
"""

from __future__ import annotations

import _thread
import asyncio
import os
import sqlite3
import threading
import time
from dataclasses import dataclass, field

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.completion import ThreadedCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.filters import Condition
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.input import create_input
from prompt_toolkit.key_binding import KeyBindings, KeyPress
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.containers import ConditionalContainer, HSplit, VSplit
from prompt_toolkit.layout.controls import BufferControl, UIContent, UIControl
from prompt_toolkit.layout.processors import (
    AfterInput,
    BeforeInput,
    ConditionalProcessor,
    PasswordProcessor,
)
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

from . import views as view
from .common import Problem, redact
from .editor import CommandHistory, Suggestions, cycle_agent, depth, plugin_hint
from .idle import ActivityInput, Idle
from .picker import Picker
from .processes import clipboard


@dataclass
class Request:
    mode: str
    title: str = ""
    initial: str = ""
    secret: bool = False
    picker: Picker | None = None
    result: object = None
    error: BaseException | None = None
    event: threading.Event = field(default_factory=threading.Event)


@dataclass
class Selection:
    """Copie des lignes visibles au début du geste, même si la réponse continue d’arriver."""

    rows: list[view.Line]
    start: tuple[int, int]
    end: tuple[int, int]
    dragging: bool = True

    def render(self):
        (top, left), (bottom, right) = sorted((self.start, self.end))
        rows = self.rows.copy()
        lines = []
        # prompt_toolkit fournit des indices de caractères après conversion des cellules larges.
        for y in range(top, bottom + 1):
            fragments = []
            text = []
            offset = 0
            for style, part in rows[y]:
                a = max(0, left - offset) if y == top else 0
                b = min(len(part), right + 1 - offset) if y == bottom else len(part)
                offset += len(part)
                if a >= b or "class:message" not in style:
                    fragments.append((style, part))
                    continue
                while b < len(part) and get_cwidth(part[b]) == 0:
                    b += 1
                if a:
                    fragments.append((style, part[:a]))
                fragments.append((style + " reverse", part[a:b]))
                text.append(part[a:b])
                if b < len(part):
                    fragments.append((style, part[b:]))
            rows[y] = fragments
            lines.append("".join(text).rstrip())
        return rows, "\n".join(lines).strip("\n")


class Composer(BufferControl):
    def __init__(self, board, **kwargs):
        self.board = board
        super().__init__(**kwargs)

    def mouse_handler(self, mouse_event):
        if mouse_event.event_type == MouseEventType.MOUSE_DOWN:
            if mouse_event.button == MouseButton.RIGHT and self.board.has_selection():
                self.board.copy_selection()
                return None
            self.board.selection = None
        return super().mouse_handler(mouse_event)


class Pane(UIControl):
    def __init__(self, board, footer=False):
        self.board = board
        self.footer = footer
        self.rows = []
        self.size = None

    def mouse_handler(self, mouse_event):
        board = self.board
        event = mouse_event.event_type
        if board.mode not in ("read", "work") or board.idle.active:
            return NotImplemented
        if event in (MouseEventType.SCROLL_UP, MouseEventType.SCROLL_DOWN):
            board.selection = None
            step = 3 if event == MouseEventType.SCROLL_UP else -3
            board.scroll = max(0, board.scroll + step)
            return None
        if self.footer or not self.rows:
            return NotImplemented
        point = (mouse_event.position.y, mouse_event.position.x)
        if not 0 <= point[0] < len(self.rows):
            return NotImplemented
        if event == MouseEventType.MOUSE_DOWN:
            if mouse_event.button == MouseButton.RIGHT and board.has_selection():
                board.copy_selection()
            elif mouse_event.button == MouseButton.LEFT:
                board.buffer.exit_selection()
                board.feedback = ("", 0.0)
                board.selection = Selection(self.rows, point, point)
            else:
                return NotImplemented
        elif (
            board.selection
            and board.selection.dragging
            and event in (MouseEventType.MOUSE_MOVE, MouseEventType.MOUSE_UP)
        ):
            board.selection.end = point
            if event == MouseEventType.MOUSE_UP:
                board.selection.dragging = False
                if board.selection.start == point or not board.selection.render()[1]:
                    board.selection = None
        else:
            return NotImplemented
        return None

    def create_content(self, width, height):
        if not width or not height:
            return UIContent(line_count=0)
        try:
            if self.footer:
                rows = self.board.footer(width, height)
            else:
                if self.size != (width, height):
                    self.board.selection = None
                    self.size = (width, height)
                if self.board.selection:
                    rows, _ = self.board.selection.render()
                else:
                    rows = self.rows = self.board.draw(width, height)
        except Exception as exc:
            self.board.last_error = exc
            rows = [[("", self.board.ui.clean(str(exc))[:width])]]
        return UIContent(
            get_line=lambda i: rows[i] if 0 <= i < len(rows) else [],
            line_count=len(rows),
            show_cursor=False,
        )


class Screen:
    def __init__(self, host):
        self.host = host
        self.ui = host.ui
        self.start_time = time.monotonic()
        self.idle = Idle()
        self.preview = False
        self.req = None
        self.entries = []
        self.selection = None
        self.feedback = ("", 0.0)
        self.extended_keys = False
        self.scroll = 0
        self.skip_menu = False
        self.highlight = -1
        self._menu = []
        self._query = None
        self.started = threading.Event()
        self.stopped = threading.Event()
        self.thread = None
        self.loop = None
        self.app = None
        self.last_error = None
        self.toast = ("", 0.0)
        self.answer_until = 0.0
        self.demo_start = 0.0
        self._cancel_sent = False
        self.inbox = None
        self.work_draft = None
        self._action = False
        self._history = CommandHistory()
        self._picker_time = 0.0
        self._tail_key = None
        self._tail_rows = []

    @property
    def mode(self):
        return self.req.mode if self.req else "work"

    @property
    def steering(self):
        return self.mode == "work" and self.inbox is not None

    @property
    def picker(self):
        return self.req.picker if self.req else None

    @property
    def palette(self):
        return self.picker.preview if self.picker and self.mode == "theme" else self.ui.palette

    def launch(self):
        self.sync_session()
        self.thread = threading.Thread(target=self._run, name="asclii-terminal", daemon=True)
        self.thread.start()
        if not self.started.wait(7) or self.stopped.is_set():
            raise Problem(str(self.last_error or "Écran interactif indisponible."))

    def stop(self):
        if self.loop and not self.stopped.is_set():
            try:
                self.loop.call_soon_threadsafe(self._quit)
            except RuntimeError:
                pass
        if self.thread:
            self.thread.join(3)

    def _quit(self):
        if self.app and self.app.is_running and not self.app.is_done:
            self.app.exit()

    def _run(self):
        try:
            self._create_app()

            def start():
                self.loop = asyncio.get_running_loop()
                self.app.create_background_task(self._tick())
                self.started.set()

            self.app.run(pre_run=start, handle_sigint=False, set_exception_handler=False)
        except BaseException as ex:
            self.last_error = ex
        finally:
            self.stopped.set()
            self.started.set()
            if self.req:
                self.req.error = self.last_error or EOFError()
                self.req.event.set()

    def available(self):
        return (
            self.mode == "read"
            and self.selection is None
            and self.ui.activity is None
            and not self.answer_until
            and self.host.s.pending.get("stage") != "poll"
            and not self.host.jobs.active()
        )

    async def _tick(self):
        while self.app.is_running:
            now = time.monotonic()
            self.idle.tick(now, self.available())
            animated = (
                self.ui.activity is not None
                or not self.entries
                or self.mode in ("theme", "motion", "demo", "read")
                or bool(self.answer_until)
                or bool(self.toast[0])
            )
            if animated:
                self.app.invalidate()
            if self.toast[0] and self.toast[1] < now:
                self.toast = ("", 0.0)
            if self.answer_until and self.answer_until < now:
                self.answer_until = 0.0
            fps = (
                16
                if self.ui.activity
                or self.mode in ("motion", "demo")
                or self.answer_until
                or self.idle.active
                else 10
            )
            if self.host.cfg.motion == "calme":
                fps = 8
            await asyncio.sleep(1 / fps if animated else 0.15)

    def _create_app(self):
        # Les invites de confirmation et les secrets n'utilisent ni le
        # compléteur ni l'historique du composeur.
        self.suggest = Suggestions(self.host)
        self.buffer = Buffer(
            history=self._history,
            multiline=True,
            completer=ThreadedCompleter(self.suggest),
            complete_while_typing=Condition(self._complete_file),
            read_only=Condition(lambda: self.mode in ("work", "demo") and not self.steering),
            on_text_changed=self._changed,
        )
        self.control = Composer(
            self,
            buffer=self.buffer,
            input_processors=[
                ConditionalProcessor(
                    PasswordProcessor(char="•"),
                    filter=Condition(lambda: bool(self.req and self.req.secret)),
                ),
                BeforeInput(self._prefix),
                AfterInput(self._hint),
            ],
            include_default_input_processors=True,
        )

        def gutter():
            if self.idle.active:
                return 0
            width = self.app.output.get_size().columns if self.app else 80
            return max(1, min(4, width // 28), (width - 116) // 2)

        def paper():
            return self.palette.fg + " bg:" + self.palette.bg

        def input_style():
            return self.palette.fg + " bg:" + self.palette.field

        def pad():
            return 1 if self.app and self.app.output.get_size().rows >= 17 else 0

        def bottom_height():
            return 1 + pad() if self.host.cfg.statusline != "off" or self.mode != "read" else pad()

        def field_height():
            rowcount = self.buffer.document.line_count
            if self.app and self.buffer.text and not self.req_secret:
                width = max(10, self.app.output.get_size().columns - 2 * gutter() - 6)
                rowcount += sum(len(line) // width for line in self.buffer.text.splitlines())
            return max(1, min(rowcount, 5 if pad() else 2))

        self.prompt_window = Window(
            self.control,
            height=field_height,
            wrap_lines=True,
            always_hide_cursor=Condition(lambda: self.mode in ("work", "demo") and not self.steering),
            style=input_style,
            get_line_prefix=lambda line, wrap: "    " if line or wrap else "",
        )

        def space(height):
            return Window(height=height, style=input_style, char=" ")

        composer = HSplit(
            [
                space(pad),
                self.prompt_window,
                space(pad),
                Window(Pane(self, True), height=bottom_height, style=paper),
            ]
        )
        content = HSplit(
            [
                Window(Pane(self), style=paper, wrap_lines=False, always_hide_cursor=True),
                ConditionalContainer(composer, filter=Condition(lambda: not self.idle.active)),
            ]
        )
        root = VSplit([Window(width=gutter), content, Window(width=gutter)], style=paper)
        self.app = Application(
            layout=Layout(root, focused_element=self.prompt_window),
            key_bindings=self._bindings(),
            color_depth=depth(self.ui),
            full_screen=True,
            input=ActivityInput(create_input(), self),
            mouse_support=Condition(lambda: self.mode in ("read", "work")),
            after_render=self._keyboard_mode if os.environ.get("KONSOLE_VERSION") else None,
            erase_when_done=False,
            include_default_pygments_style=False,
            style=Style.from_dict({"selected-text": "reverse"}),
            min_redraw_interval=0.018,
            max_render_postpone_time=None,
            terminal_size_polling_interval=0.22,
        )
        self.app.ttimeoutlen = 0.09
        self.app.timeoutlen = 0.18

    def _keyboard_mode(self, app):
        # Konsole envoie sinon le même octet pour Ctrl+C et Ctrl+Shift+C.
        # Garder la distinction même sans sélection pour ne pas effacer le brouillon.
        enabled = not app.is_done and self.mode in ("read", "work")
        if enabled != self.extended_keys:
            app.output.write_raw("\x1b[>1u" if enabled else "\x1b[<u")
            app.output.flush()
            self.extended_keys = enabled

    @property
    def req_secret(self):
        return bool(self.req and self.req.secret)

    def _complete_file(self):
        if self.mode != "read":
            return False
        value = self.buffer.document.text_before_cursor
        return "@" in value or value.startswith(("/read ", "/mention "))

    def _changed(self, buffer):
        self.selection = None
        self.highlight = -1
        self.skip_menu = False
        self._query = None
        if self.picker:
            self.picker.refresh(buffer.text)
            self._picker_time = time.monotonic()
        elif self.mode == "read" and buffer.text:
            self.scroll = 0
            self.answer_until = 0.0
            self.toast = ("", 0.0)

    def _completions(self):
        if self.skip_menu or self.mode != "read":
            return []
        doc = self.buffer.document
        if not doc.is_cursor_at_the_end:
            return []
        value = doc.text_before_cursor
        if not value.startswith("/") and "@" not in value:
            return []
        if value.startswith("//") or "\n" in value:
            return []
        if self._complete_file():
            state = self.buffer.complete_state
            return state.completions if state else []
        if self._query != value:
            self._query = value
            self._menu = list(self.suggest.get_completions(doc, None))
        return self._menu

    def _prefix(self):
        p = self.palette
        if self.steering:
            return [(p.accent2 + " bold", "  ❯ ")]
        if self.mode == "work":
            if working := self.ui.activity:
                phase = working.phase
                msg = {"think": "Réflexion", "speak": "Réponse en cours", "tool": "Traitement"}.get(
                    phase, "Travail en cours"
                )
                hint = "Ctrl+Shift+C pour copier" if self.has_selection() else "Ctrl+C pour interrompre"
                return [(p.marker, "  ● "), (p.muted, " " + msg), (p.faint, "    " + hint)]
            return [(p.faint, "  ·")]
        if self.mode == "demo":
            return [(p.accent2, "  ◇  "), (p.muted, "Aperçu local"), (p.faint, "    Échap pour fermer")]
        if self.picker:
            return [(p.accent2, "  / ")]
        if self.mode == "confirm":
            return [(p.accent2 + " bold", "  ? "), (p.fg, " Autoriser ?  "), (p.muted, "[o/N]  ")]
        if self.req_secret:
            label = "Mot de passe" if "mot de passe" in self.req.title.lower() else "Clé API"
            return [(p.accent2, "  • "), (p.fg, f" {label}  ")]
        return [(p.accent2 + " bold", "  ❯ ")]

    def _hint(self):
        if self.steering and not self.buffer.text:
            return [(self.palette.faint, "Précise ta demande…")]
        if (
            self.mode == "read"
            and self.req
            and not self.req_secret
            and self.buffer.document.is_cursor_at_the_end
            and (hint := plugin_hint(self.buffer.text))
        ):
            return [(self.palette.faint, hint)]
        if self.buffer.text or not self.req or self.mode in ("confirm", "demo") or self.req_secret:
            return []
        p = self.palette
        if self.mode == "read":
            hint = "Décris ta tâche…"
            if self.host.s.pending:
                hint = "/continue ou /cancel"
        elif self.mode == "theme":
            hint = "Nom, duo ou code #RRGGBB"
        elif self.picker:
            hint = "Filtrer…"
        else:
            hint = self.req.title
        return [(p.faint, view.shorten(hint, max(1, self.app.output.get_size().columns - 12)))]

    def has_selection(self):
        return self.mode in ("read", "work") and bool(self.selection or self.buffer.selection_state)

    def copy_selection(self):
        if not self.has_selection():
            return
        if self.selection:
            _, text = self.selection.render()
        else:
            _, data = self.buffer.document.cut_selection()
            text = data.text
        if not text:
            return
        try:
            clipboard(text)
        except Problem as exc:
            self.feedback = (str(exc), time.monotonic() + 4)
            return
        self.selection = None
        self.buffer.exit_selection()
        self.feedback = ("Sélection copiée", time.monotonic() + 2)

    def _bindings(self):
        keys = KeyBindings()

        # En mode CSI u, Konsole encode aussi les autres Ctrl+lettre et Alt+lettre.
        # Réinjecter leur forme classique pour les raccourcis et l’édition de texte.
        def translate(sequence, *presses):
            @keys.add("escape", *sequence, eager=True)
            def forward(event):
                for press in reversed(presses):
                    event.app.key_processor.feed(press, first=True)

        if os.environ.get("KONSOLE_VERSION"):
            for code in range(ord("a"), ord("z") + 1):
                if code != ord("c"):
                    translate(f"[{code};5u", KeyPress(Keys("c-" + chr(code)), chr(code - 96)))
                translate(f"[{code};3u", KeyPress(Keys.Escape), KeyPress(chr(code)))

        # CSI u et modifyOtherKeys peuvent encoder le C en minuscule ou en majuscule.
        @keys.add("escape", *"[99;6u", eager=True)
        @keys.add("escape", *"[67;6u", eager=True)
        @keys.add("escape", *"[27;6;99~", eager=True)
        @keys.add("escape", *"[27;6;67~", eager=True)
        def copy(e):
            self.copy_selection()

        @keys.add("escape", *"[99;5u", eager=True)
        @keys.add("c-c", eager=True)
        def interrupt(e):
            if self.has_selection():
                if self.extended_keys:
                    self.feedback = (
                        "Ctrl+Shift+C pour copier · Échap pour désélectionner",
                        time.monotonic() + 2,
                    )
                else:
                    # Sur un terminal classique, les deux raccourcis peuvent être identiques.
                    self.copy_selection()
            elif self.req:
                if self.mode == "read":
                    self.buffer.reset()
                    self.scroll = 0
                    self.clear_notice()
                elif self.mode in ("theme", "motion", "pick", "demo"):
                    self.finish(None)
                else:
                    self.finish(None, KeyboardInterrupt())
            elif not self._cancel_sent and self._action:
                self._cancel_sent = True
                _thread.interrupt_main()

        @keys.add("c-d", eager=True)
        def eof(e):
            if self.mode == "read" and not self.buffer.text:
                self.finish(None, EOFError())
            elif self.mode == "read":
                self.buffer.delete()
            elif self.req:
                self.finish(None)

        @keys.add("escape", *"[13;3u")
        @keys.add("escape", "enter")
        def multiline(e):
            if (self.mode in ("read", "ask") or self.steering) and not self.req_secret:
                self.buffer.insert_text("\n")

        @keys.add(
            "escape",
            filter=Condition(
                lambda: (
                    self.has_selection()
                    or self.mode not in ("read", "work")
                    or (self.mode == "read" and (not self.host.cfg.vim or bool(self._completions())))
                )
            ),
        )
        def escape(e):
            if self.has_selection():
                self.selection = None
                self.buffer.exit_selection()
                self.feedback = ("", 0.0)
            elif self.picker or self.mode == "demo":
                self.finish(None)
            elif self.mode in ("ask", "confirm"):
                self.finish(None, KeyboardInterrupt())
            elif self.mode == "read":
                self.buffer.cancel_completion()
                self.skip_menu = True
                self.highlight = -1
                self.clear_notice()
                self.scroll = 0

        @keys.add("enter", eager=True)
        def accept(e):
            self._accept()

        @keys.add("up")
        @keys.add("down")
        def arrow(e):
            up = e.key_sequence[0].key == "up"
            direction = -1 if up else 1
            if self.picker:
                self.picker.move(direction)
                return
            options = self._completions()
            if options:
                self.highlight = (
                    (self.highlight + direction) % len(options)
                    if self.highlight >= 0
                    else (len(options) - 1 if up else 0)
                )
                return
            if self.steering:
                if up:
                    self.buffer.cursor_up()
                else:
                    self.buffer.cursor_down()
            elif self.mode == "read":
                if self.buffer.document.line_count == 1 and not self.host.s.pending:
                    mode = cycle_agent(self.host, direction)
                    self.feedback = (
                        f"↑↓  {mode} · {self.host.ext.agents[mode][0]}",
                        time.monotonic() + 1.5,
                    )
                elif up:
                    self.buffer.auto_up()
                else:
                    self.buffer.auto_down()

        @keys.add("c-up", filter=Condition(lambda: self.mode == "read"))
        @keys.add("c-down", filter=Condition(lambda: self.mode == "read"))
        def history(e):
            if e.key_sequence[0].key == "c-up":
                self.buffer.history_backward()
            else:
                self.buffer.history_forward()

        @keys.add("pageup")
        @keys.add("pagedown")
        def page(e):
            self.selection = None
            up = e.key_sequence[0].key == "pageup"
            if self.picker:
                self.picker.move(-8 if up else 8)
            else:
                step = max(2, self.app.output.get_size().rows - 11)
                self.scroll = max(0, self.scroll + (step if up else -step))

        @keys.add("end", filter=Condition(lambda: bool(self.scroll)))
        def to_end(e):
            self.selection = None
            self.scroll = 0

        @keys.add("tab")
        @keys.add("s-tab")
        def complete(e):
            backward = e.key_sequence[0].key == "s-tab"
            if self.mode in ("theme", "motion"):
                self._tab(-1 if backward else 1)
            elif self.mode == "pick":
                self.picker.move(-1 if backward else 1)
            elif self.mode == "read":
                options = self._completions()
                if options:
                    self._apply(options[self.highlight % len(options) if self.highlight >= 0 else 0])
                elif self._complete_file():
                    self.buffer.start_completion(select_first=False)

        @keys.add("left", filter=Condition(lambda: self.mode in ("theme", "motion")))
        @keys.add("right", filter=Condition(lambda: self.mode in ("theme", "motion")))
        def tab(e):
            self._tab(-1 if e.key_sequence[0].key == "left" else 1)

        @keys.add("c-l")
        def wipe(e):
            self.selection = None
            if self.mode == "read":
                self.entries = []
                self.scroll = 0
                self.clear_notice()
            self.app.invalidate()

        @keys.add("c-u", filter=Condition(lambda: self.mode in ("theme", "motion", "pick")))
        def clear_filter(e):
            self.buffer.text = ""

        # Le réglage est lu à chaque frappe, y compris après /keymap.
        def bind_shortcut(key):
            @keys.add(
                key, filter=Condition(lambda: self.mode == "read" and key in self.host.cfg.keymap.values())
            )
            def shortcut(event):
                cmd = next((k for k, v in self.host.cfg.keymap.items() if v == key), None)
                if cmd:
                    if cmd not in ("new", "sessions") and self.buffer.text:
                        self.host.draft = self.buffer.text
                    self.finish("/" + cmd)

        for key in ["c-" + ch for ch in "befghjknoprtuy"] + ["f" + str(i) for i in range(2, 13)]:
            bind_shortcut(key)
        return keys

    def _tab(self, step):
        self.buffer.reset()
        self.picker.change_tab(step)
        self._picker_time = time.monotonic()

    def _apply(self, completion):
        self.buffer.apply_completion(completion)
        if not self.buffer.text.endswith(" "):
            self.buffer.insert_text(" ")

    def _send_guidance(self):
        token = self.inbox
        text = self.buffer.text.strip()
        if not token or not text:
            return
        if (
            len(text) > 800000
            or redact(text, self.ui.secret) != text
            or any(
                key.key and key.key in text
                for client in tuple(self.host.clients.values())
                for key in client.chain
            )
        ):
            self.feedback = (
                "Message trop long ou contenant une clé. Corrige-le avant l’envoi.",
                time.monotonic() + 5,
            )
            return
        try:
            sent = self.host.store.submit_guidance(token, text)
        except (Problem, OSError, sqlite3.Error):
            sent = False
        if not sent:
            self.feedback = ("Message non envoyé · brouillon conservé", time.monotonic() + 4)
            return
        self.buffer.reset()
        self.add("user", self.ui.clean(text))
        self.feedback = ("Précision reçue · reprise automatique", time.monotonic() + 2)

    def _accept(self):
        if self.steering:
            self._send_guidance()
            return
        if not self.req:
            return
        if self.mode == "demo":
            self.finish(None)
            return
        if self.picker:
            if not self.picker.rows:
                return
            if self.mode == "theme" and self.picker.tab == 1:
                self._tab(1)
                return
            self.finish(self.picker.result())
            return
        if self.mode == "read":
            options = self._completions()
            if self.highlight >= 0 and options:
                self._apply(options[self.highlight % len(options)])
                if not self.buffer.text.startswith("/") or self._complete_file():
                    return
            self.buffer.append_to_history()
        self.finish(self.buffer.text)

    def _open(self, req):
        if self.req:
            req.error = Problem("Une autre saisie est active.")
            req.event.set()
            return
        if self.buffer.text:
            self.work_draft = self.buffer.document
        selection = self.selection if req.mode == "read" else None
        self.selection = None
        self.req = req
        self._action = False
        self.highlight = -1
        self.skip_menu = False
        self._menu = []
        self._query = None
        self._picker_time = time.monotonic()
        self.idle.reset(self._picker_time)
        if self.preview and self.available():
            self.idle.since = self._picker_time
        self.preview = False
        if req.mode == "demo":
            self.demo_start = self._picker_time
        self.buffer.history = self._history if req.mode == "read" else InMemoryHistory()
        if req.mode == "read" and self.work_draft:
            self.buffer.reset(self.work_draft)
            self.work_draft = None
        else:
            self.buffer.reset(Document(req.initial))
        self.selection = selection
        self.app.editing_mode = (
            EditingMode.VI if req.mode == "read" and self.host.cfg.vim else EditingMode.EMACS
        )
        self.app.vi_state.reset()
        self.app.invalidate()

    def finish(self, value, error=None):
        req = self.req
        if req is None:
            return
        req.result = value
        req.error = error
        self.buffer.reset()
        self.req = None
        if self.work_draft and self.steering:
            self.buffer.reset(self.work_draft)
            self.work_draft = None
        self.selection = None
        self._action = True
        self._cancel_sent = False
        self.scroll = 0
        req.event.set()
        self.app.invalidate()

    def prompt(self, mode, title="", initial="", secret=False, picker=None):
        if self.stopped.is_set():
            raise Problem(str(self.last_error or "Console fermée."))
        req = Request(mode, title, initial, secret, picker)
        self.loop.call_soon_threadsafe(self._open, req)
        try:
            while not req.event.wait(0.15):
                if self.stopped.is_set():
                    raise EOFError
        except KeyboardInterrupt:
            if not req.event.is_set():
                self.loop.call_soon_threadsafe(self.finish, None)
                req.event.wait(1)
            raise
        if req.error:
            raise req.error
        return req.result

    def choose(self, title, rows, selected="", search=""):
        if not rows:
            self.ui.info("Aucun choix disponible.")
            return None
        items = [(k, self.ui.clean(v)) for k, v in rows]
        return self.prompt(
            "pick",
            title,
            search,
            picker=Picker("pick", self.host.cfg, self.ui.palette, items, selected, search=search),
        )

    def gallery(self, which, tab=0, search=""):
        picker = Picker(which, self.host.cfg, self.ui.palette, tab=tab, search=search)
        title = "Thèmes" if which == "theme" else "Animations"
        return self.prompt(which, title, search, picker=picker)

    def poke(self):
        if self.app and self.app.is_running:
            self.app.invalidate()

    def clear_notice(self):
        self.answer_until = 0.0
        self.toast = ("", 0.0)

    def notice(self, message):
        self.toast = (message, time.monotonic() + 3.6)
        self.poke()

    def add(self, kind, value):
        if kind == "ok" and "\n" not in value and len(value) <= 104:
            self.notice("✓  " + value)
            return
        self.toast = ("", 0.0)
        if kind in ("user", "answer", "warning", "error"):
            self._tail_key = None
            self._tail_rows = []
        if kind == "user":
            self.clear_notice()
        self.scroll = 0
        stamp = time.strftime("%H:%M  ") if self.host.cfg.timestamps else ""
        self.entries.append(view.Entry(kind, value, stamp))
        if len(self.entries) > 700:
            self.entries = self.entries[-600:]
        self.poke()

    def sync_session(self):
        self.clear_notice()
        self._tail_key = None
        self._tail_rows = []
        entries = []
        for turn in self.host.s.turns[-120:]:
            entries.append(view.Entry("user", self.ui.clean(turn["user"])))
            entries.append(view.Entry("answer", self.ui.clean(turn["assistant"])))
        self.entries = entries
        self.scroll = 0
        self.poke()

    def _timeline(self, w, h, p, extra=None):
        rows = []
        cutoff = h + self.scroll
        if extra:
            rows = extra[:]
        for entry in reversed(self.entries):
            rows[0:0] = entry.lines(p, w, self.host.cfg.raw)
            if len(rows) > cutoff:
                break
        self.scroll = min(self.scroll, max(0, len(rows) - h))
        end = len(rows) - self.scroll
        return rows[max(0, end - h) : end]

    def _log(self, page, p, extra=None):
        lines = self._timeline(page.w, max(0, page.h - 1), p, extra)
        for i, row in enumerate(lines):
            page.at(0, i, row)
        if self.toast[0] and page.h:
            page.at(0, page.h - 1, [(p.accent2 + " class:message", view.shorten(self.toast[0], page.w))])

    def _working(self, page, p, activity, now):
        cfg = self.host.cfg
        phase = activity.phase
        elapsed = max(0.0, now - activity.since)
        if phase == "speak":
            art_h = min(10, max(3, page.h // 3))
        elif phase == "think":
            art_h = min(19, max(4, page.h * 2 // 3))
        else:
            art_h = min(9, max(3, page.h // 3))
        remaining = max(0, page.h - art_h)
        if self.scroll:
            self._log(page, p)
            return
        text = activity.text
        tail = []
        if text:
            key = (text, phase, p.name, page.w)
            if self._tail_key != key:
                safe = self.ui.clean(text[-4500:])
                kind = "answer" if phase == "speak" else "tool_result"
                self._tail_rows = view.Entry(kind, safe).lines(p, page.w, True)
                if self._tail_rows:
                    self._tail_rows[-1].append((p.fg, "▏"))
                self._tail_key = key
            tail = self._tail_rows[-max(2, remaining - 1) :]
        before = self._timeline(page.w, max(0, remaining - len(tail) - 1), p)
        for i, row in enumerate(before):
            page.at(0, i, row)
        y = len(before) if phase == "speak" else max(len(before), (page.h - art_h - len(tail)) // 2)
        box = view.Sheet(page.w, art_h)
        view.activity(
            box,
            p,
            phase,
            elapsed,
            cfg,
            label=activity.label,
            energy=activity.power(now),
            index=activity.scene_index,
        )
        page.draw(0, y, box.lines)
        page.draw(0, y + art_h, tail)

    def _reading(self, page, p, now):
        """Le lys reste visible dans la marge, sans recouvrir le code ni les tableaux."""
        cfg = self.host.cfg
        if page.w < 18 or page.h < 6:
            return self._log(page, p)
        wide = page.w >= 72
        h = min(14, page.h - 1, page.w // 9) if wide else min(7, page.h // 3)
        w = min(page.w, round(h * 2.45))
        log = view.Sheet(page.w - w - 1 if wide else page.w, page.h if wide else page.h - h)
        self._log(log, p)
        page.draw(0, 0, log.lines)
        name, t, _ = view.sequence("home", now - self.start_time, cfg.motifs.get("home"), cfg.motion)
        art = view.artwork(p, name, w, h, t, ascii_only=cfg.tui == "ascii", fade=0.72)
        page.draw(page.w - w if wide else (page.w - w) // 2, (page.h - h) // 2 if wide else log.h, art)

    def _demonstration(self, page, p, now):
        iteration = int((now - self.demo_start) // 20)
        t = (now - self.demo_start) % 20
        tick = t
        caption = "Accueil"
        phase = "home"
        if t >= 13:
            phase = "speak"
            caption = "Réponse"
            tick = t - 13
        elif t >= 4:
            phase = "think"
            caption = "Réflexion"
            tick = t - 4
        stage = view.Sheet(page.w, max(page.h - 3, 1))
        if phase == "home":
            view.start_page(stage, p, tick, self.host.cfg, True)
        else:
            from math import sin

            view.activity(
                stage, p, phase, tick, self.host.cfg, energy=0.58 + 0.35 * sin(tick * 4.5), index=iteration
            )
        page.draw(0, 0, stage.lines)
        if phase == "home":
            page.mid(page.h - 3, [(p.accent2, caption)])
        if phase == "speak":
            message = "Je peux lire les fichiers du projet, proposer des modifications et lancer les tests."
            page.mid(page.h - 2, [(p.fg, view.shorten(message[: int(tick * 15)], page.w - 2))])

    def draw(self, width, height):
        p = self.palette
        now = time.monotonic()
        sheet = view.Sheet(width, height)
        if self.idle.active:
            from .garden import frame

            art = frame(
                width,
                height,
                now - self.idle.since,
                p,
                ascii_only=self.host.cfg.tui == "ascii",
                speed=self.host.cfg.motion,
            )
            sheet.draw((width - view.cells(art[0])) // 2, (height - len(art)) // 2, art)
            return sheet.lines
        top = 3 if height > 15 else 2 if height >= 7 else 0
        if top:
            identity = view.identity(self.host, width, p)
            sheet.at(0, top - 2, [(ink + " class:message", text) for ink, text in identity])
        body = view.Sheet(width, max(1, height - top))
        mode = self.mode
        cfg = self.host.cfg
        if self.picker:
            pick = self.picker
            if mode == "pick":
                rows = [(self.ui.clean(r.value), r.label) for r in pick.rows]
                view.menu(body, p, self.req.title, rows, pick.index)
            else:
                rows = [(r.value, r.label, r.paint) for r in pick.rows]
                t = now - self.start_time if mode == "theme" else now - self._picker_time
                view.selector(
                    body,
                    p,
                    self.req.title,
                    rows,
                    pick.index,
                    pick.tabs(width < 54),
                    pick.tab,
                    t,
                    themes=mode == "theme",
                    ascii_only=cfg.tui == "ascii",
                    speed=cfg.motion,
                    selected=pick.selected,
                    demo_phase=pick.phase,
                )
        elif mode == "demo":
            self._demonstration(body, p, now)
        elif mode == "read" and (options := self._completions()):
            rows = [(c.display_text, c.display_meta_text) for c in options]
            view.menu(
                body,
                p,
                "Commandes" if self.buffer.text.startswith("/") else "Fichiers",
                rows,
                self.highlight,
                compact=True,
            )
            count = min(max(1, body.h - (3 if body.h >= 6 else 1)), 10, len(rows))
            avail = max(0, body.h - count - 3)
            if avail > 0:
                summary = view.Sheet(width, avail)
                if self.entries:
                    self._reading(summary, p, now)
                elif avail >= 8:
                    view.start_page(summary, p, now - self.start_time, cfg, True, short=True)
                body.draw(0, 0, summary.lines)
        elif (working := self.ui.activity) is not None:
            self._working(body, p, working, now)
        elif mode in ("ask", "confirm"):
            extra = view.Entry("heading", self.ui.clean(self.req.title)).lines(p, width, True)
            self._log(body, p, extra)
        elif self.entries:
            if self.answer_until > now and body.h > 8 and not self.scroll:
                t = now - (self.answer_until - 0.9)
                stage = view.Sheet(width, min(7, body.h // 3))
                view.activity(stage, p, "speak", max(0, t), cfg, energy=0.88)
                body.draw(0, 0, stage.lines)
                log = view.Sheet(width, body.h - stage.h)
                self._log(log, p)
                body.draw(0, stage.h, log.lines)
            elif mode == "read":
                self._reading(body, p, now)
            else:
                self._log(body, p)
        else:
            note = self.toast[0] or (
                "Tâche en attente   /continue   /cancel" if self.host.s.pending else ""
            )
            view.start_page(
                body,
                p,
                now - self.start_time,
                cfg,
                bool(self.host.client.key),
                message=note,
                provider=self.host.client.name,
            )
        sheet.draw(0, top, body.lines)
        return sheet.lines

    def footer(self, width, height):
        p = self.palette
        sheet = view.Sheet(width, height)
        if self.idle.active:
            return sheet.lines
        if self.mode in ("read", "work") and self.feedback[1] > time.monotonic():
            line = [(p.accent2, self.feedback[0])]
        elif self.has_selection():
            line = [(p.accent2, "Ctrl+Shift+C  copier"), (p.muted, "    Échap  désélectionner")]
        elif self.mode == "theme":
            if self.picker.tab == 1:
                action = "Entrée  seconde couleur"
            else:
                action = "Entrée  appliquer"
            line = [
                (p.muted, "↑↓  choisir    "),
                (p.accent2, "Tab  composer    "),
                (p.muted, action + "    Échap  annuler"),
            ]
        elif self.mode == "motion":
            line = [
                (p.muted, "↑↓  choisir    "),
                (p.accent2, "Tab  phase    "),
                (p.muted, "Entrée  appliquer    Échap  annuler"),
            ]
        elif self.mode == "pick":
            line = [(p.muted, "↑↓  choisir    Entrée  valider    Échap  fermer")]
        elif self.mode in ("confirm", "ask"):
            line = [(p.muted, "Entrée  valider    Échap  annuler")]
        elif self.mode == "demo":
            line = [(p.muted, "Boucle de démonstration    ·    Aucun appel API")]
        elif self.host.cfg.statusline == "off":
            return sheet.lines
        elif self.steering:
            line = [
                (p.accent, "Entrée  envoyer"),
                (p.muted, "    Ctrl+C  interrompre    ·    " + self.host.s.model),
            ]
        elif self.mode == "work" and self.ui.activity:
            line = [(p.muted, self.host.s.model), (p.faint, "    ·    "), (p.accent, self.host.s.agent)]
        else:
            sheet.at(0, 0, view.footer(self.host, p, width, self.scroll))
            return sheet.lines
        if self.mode in ("read", "work"):
            line = view.with_context(self.host, p, width, line)
        sheet.at(0, 0, line)
        return sheet.lines
