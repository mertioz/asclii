"""Affichage du terminal, flux, protection de la saisie et sortie JSON Lines."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime

from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.padding import Padding
from rich.rule import Rule
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from .common import Problem, redact, safe_text, short_path
from .motion import painting, sequence
from .palette import DEFAULT, THEMES, current

PETS = {
    "lynx": (" /\\_/\\ ", "( o.o )", " > ^ < "),
    "owl": (" ,___, ", " (o,o) ", " /)__) ", '  " "  '),
    "bot": ("  ╷ ╷  ", "╭─┴─┴─╮", "│ • • │", "╰─┬─┬─╯"),
    "fox": (" /\\ /\\ ", "( •ˬ• )", "  > <  "),
    "off": (),
}


def logo(theme=DEFAULT, pet="off", width=90, ascii_only=False):
    """Petit motif pour la sortie classique. Pas de bannière typographique."""
    p = THEMES.get(theme, THEMES[DEFAULT])
    if width < 32:
        return Text("  *" if ascii_only else "  ✦", style=p.accent2)
    result = Text(no_wrap=True, overflow="crop")
    for j, line in enumerate(painting("fleur", 26, 10, 0.0, p, ascii_only=ascii_only)):
        if j:
            result.append("\n")
        for tone, chars in line:
            result.append(chars, style=tone)
        friend = PETS.get(pet)
        if friend and 3 <= j < 3 + len(friend) and width >= 44:
            result.append("     " + friend[j - 3], style=p.muted)
    return result


@dataclass
class Activity:
    label: str
    phase: str
    since: float
    text: str = ""
    scene_index: int = 0
    intensity: float = 0.0
    last_chunk: float = 0.0
    envelope: tuple = ()

    def prepare_audio(self, pcm):
        # PCM16 mono à 24 kHz. Une enveloppe de 20 mesures par seconde
        # suffit à animer le dessin sans jamais enregistrer le micro.
        samples = memoryview(pcm[: len(pcm) // 2 * 2]).cast("h")
        self.envelope = tuple(
            min(1.0, (sum(abs(n) for n in samples[i : i + 1200 : 10]) / 420000) ** 0.5)
            for i in range(0, len(samples), 1200)
        )
        self.since = time.monotonic()

    def power(self, now):
        from math import exp

        if self.envelope:
            i = min(len(self.envelope) - 1, max(0, int((now - self.since) * 20)))
            return max(0.15, self.envelope[i])
        return min(1.0, 0.28 + 0.75 * self.intensity * exp(-max(0.0, now - self.last_chunk) * 2.8))

    def push(self, chunk):
        now = time.monotonic()
        if self.phase != "speak":
            self.phase = "speak"
            self.scene_index = 0
            self.since = now
            self.text = ""
        self.intensity = min(1.0, 0.48 * self.power(now) + 0.13 + min(0.62, len(chunk) / 24))
        self.last_chunk = now
        self.text = (self.text + chunk)[-8000:]


def plain_paths(text: str) -> str:
    text = re.sub(r"(?i)\b[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[e-mail]", text)
    text = re.sub(r"(?i)[a-z]:[\\/]users[\\/][^\\/\s]+", r"~", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[IP]", text)
    return re.sub(r"\b(?:org-|proj_)[a-zA-Z0-9_-]+", "[identifiant]", text)


class UI:
    def __init__(self, cfg, *, json_mode=False, plain=False, quiet=False, interactive=None, console=None):
        self.cfg = cfg
        self.json = json_mode
        self.quiet = quiet
        self.force_plain = plain
        self.interactive = (
            sys.stdin.isatty() and sys.stdout.isatty() and not json_mode and not quiet
            if interactive is None
            else interactive
        )
        self.console = console or Console(
            highlight=False,
            markup=False,
            emoji=False,
            color_system=None
            if plain or "NO_COLOR" in os.environ
            else "truecolor"
            if self.interactive and os.name == "nt"
            else "auto",
        )
        self.live = None
        self.screen = None
        self.activity = None
        self.just_streamed = False
        self.next_thought = 0
        self.host = None
        self.stream = ""
        self.warning_log = []
        self.original_title = None
        if self.interactive and os.name == "nt":
            import ctypes

            title = ctypes.create_unicode_buffer(1024)
            if ctypes.windll.kernel32.GetConsoleTitleW(title, len(title)):
                self.original_title = title.value
        self.secret = ""
        self.editor = None
        self.refresh()

    def refresh(self):
        self.palette = current(self.cfg)
        self.a, self.b, self.light, self.muted, self.amber = self.palette
        self.plain = self.force_plain or self.cfg.tui == "plain" or not self.console.is_terminal
        self.editor = None

    def begin_screen(self, host):
        self.host = host
        if not self.interactive or self.plain or self.screen is not None:
            return
        from .screen import Screen

        screen = Screen(host)
        try:
            screen.launch()
        except Exception as err:
            screen.stop()
            self.warn("Retour à la console classique · " + str(err))
            return
        self.screen = screen

    def close_screen(self):
        if self.screen:
            screen = self.screen
            screen.stop()
            self.screen = None
            if screen.last_error:
                self.warn("Rendu du terminal · " + str(screen.last_error))

    def clean(self, text) -> str:
        value = redact(safe_text(text), self.secret)
        return plain_paths(value) if self.cfg.privacy else value

    def emit(self, event, **fields):
        if self.json:
            out = json.dumps({"type": event, **fields}, ensure_ascii=False, default=str)
            print(out, flush=True)

    def restore_title(self):
        if self.original_title is not None:
            self.console.set_window_title(safe_text(self.original_title))

    def title(self, s):
        if not self.interactive or self.plain or self.cfg.title == "off":
            self.restore_title()
            return
        title = (
            self.cfg.title.replace("{model}", s.model)
            .replace("{project}", s.root.name)
            .replace("{agent}", s.agent)
        )
        self.console.set_window_title(self.clean(title)[:100])

    def banner(self, s, connected: bool, branch: str = ""):
        if self.json or self.quiet:
            return
        self.title(s)
        if self.screen:
            self.screen.poke()
            return
        c = self.console
        if self.plain:
            c.print(Text(f"asclii  /  {s.model}  /  {self.clean(short_path(s.cwd))}"))
        else:
            c.print(
                Text.assemble(
                    ("  ✦  ", self.b),
                    (self.clean(short_path(s.cwd)), self.light),
                    ("    " + s.model, self.muted),
                )
            )
        self.info("/help  ·  /models  ·  /themes" + ("  ·  /connect" if not connected else ""))
        if s.pending:
            self.warn("Tâche en attente  ·  /continue ou /cancel")

    def _line(self, kind, prefix, style, text):
        value = self.clean(text)
        if self.screen:
            self.screen.add(kind, value)
        elif self.json:
            self.emit(kind, text=value)
        elif not self.quiet:
            stamp = datetime.now().strftime("%H:%M  ") if self.cfg.timestamps else ""
            if self.plain:
                self.console.print(Text(stamp + value), soft_wrap=True)
            else:
                self.console.print(
                    Text.assemble("  ", (stamp, self.muted), (prefix, style), (value, style))
                )

    def info(self, text):
        self._line("info", "", self.muted, text)

    def ok(self, text):
        self._line("ok", "✓  ", self.a, text)

    def action(self, text):
        self._line("tool", "›  ", self.b, text)

    def interim(self, text):
        self._line("progress", "", self.light, text)

    def tool_result(self, text):
        self._line("tool_result", "│ ", self.muted, text)

    def warn(self, text):
        self.warning_log = (self.warning_log + [self.clean(text)])[-30:]
        self._line("warning", "!  ", self.amber, text)

    def error(self, text):
        self.stop_busy()
        self.warning_log = (self.warning_log + [self.clean(text)])[-30:]
        if self.quiet and not self.json:
            print(self.clean(text), file=sys.stderr)
        else:
            self._line("error", "×  ", self.amber, text)

    def heading(self, label):
        if self.json or self.quiet:
            return
        label = self.clean(label)
        if self.screen:
            self.screen.add("heading", label)
        elif self.plain:
            self.console.print(Text(label))
        else:
            self.console.print()
            self.console.print(
                Rule(Text(label, style="bold " + self.a), align="left", style=self.muted + " dim")
            )

    def table(self, headers, rows, *, kind="table"):
        rows = [[self.clean(col) for col in row] for row in rows]
        if self.screen:
            self.screen.add("table", (headers, rows))
            return
        if self.json:
            self.emit(kind, headers=list(headers), rows=rows)
            return
        if self.quiet:
            return
        if self.plain:
            self.console.print(Text("  ".join(headers)), soft_wrap=True)
            for row in rows:
                self.console.print(Text("  ".join(row)), soft_wrap=True)
            return
        grid = Table(
            box=None,
            padding=(0, 1),
            collapse_padding=True,
            pad_edge=False,
            show_header=True,
            header_style="bold " + self.muted,
        )
        for i, col in enumerate(headers):
            grid.add_column(col, style=self.a if i == 0 else None, overflow="fold")
        for row in rows:
            grid.add_row(*(Text(x) for x in row))
        self.console.print(Padding(grid, (0, 1, 0, 2)))

    def patch(self, value):
        value = self.clean(value)
        if self.screen:
            self.screen.add("diff", value)
        elif self.json:
            self.emit("diff", text=value)
        elif not self.quiet:
            if self.plain:
                self.console.print(Text(value), soft_wrap=True)
            else:
                self.console.print(
                    Syntax(
                        value,
                        "diff",
                        theme="ansi_dark",
                        background_color="default",
                        word_wrap=True,
                        padding=(0, 2),
                    )
                )

    def answer(self, value):
        self.stop_busy()
        value = self.clean(value)
        if self.screen:
            self.screen.add("answer", value)
        elif self.json:
            self.emit("answer", text=value)
        elif self.quiet or self.plain or self.cfg.raw:
            self.console.print(Text(value), soft_wrap=True)
        else:
            self.console.print()
            self.console.print(Text("  ✦", style=self.b))
            md = Markdown(
                value,
                code_theme="monokai" if self.cfg.theme != "glacier" else "friendly",
                hyperlinks=False,
                inline_code_theme="ansi_dark",
            )
            self.console.print(Padding(md, (0, 2)))
            self.console.print()

    def busy(self, label, *, phase="tool"):
        self.stop_busy()
        self.just_streamed = False
        self.stream = ""
        self.label = self.clean(label)
        self.started = time.monotonic()
        if self.json:
            self.emit("working", text=self.label)
            return
        if not self.interactive or self.plain:
            return
        self.activity = Activity(self.label, phase, self.started)
        if phase == "think":
            self.activity.scene_index = self.next_thought
            self.next_thought = (self.next_thought + 1) % 4
        if self.screen:
            self.screen.clear_notice()
            self.screen.poke()
            return

        def display():
            event = self.activity
            if event is None:
                return Text("")
            now = time.monotonic()
            elapsed = now - event.since
            name, t, fade = sequence(
                event.phase, elapsed, self.cfg.motifs.get(event.phase), self.cfg.motion, event.scene_index
            )
            width = max(10, self.console.width - 5)
            art = Text(no_wrap=True, overflow="crop")
            label = {"think": "Réflexion", "speak": "Réponse"}.get(event.phase, event.label)
            if self.cfg.motion != "off" and self.console.height >= 13:
                for line in painting(
                    name,
                    min(width, 34),
                    7,
                    t,
                    self.palette,
                    energy=event.power(now),
                    ascii_only=self.cfg.tui == "ascii",
                    fade=fade,
                ):
                    for ink, text in line:
                        art.append(text, style=ink)
                    art.append("\n")
            art.append(label + "  ", style=self.b)
            art.append(f"{int(elapsed)} s", style=self.muted)
            lines = self.clean(event.text).splitlines()[-6:]
            tail = Text("\n".join(lines)[-width * 6 :], overflow="fold")
            return Padding(Group(art, tail), (0, 2)) if event.text else Padding(art, (0, 2))

        self.live = Live(
            console=self.console,
            get_renderable=display,
            refresh_per_second=14,
            transient=True,
            redirect_stdout=False,
            redirect_stderr=False,
        )
        self.live.start(refresh=True)

    def set_busy(self, text):
        self.label = self.clean(text)
        if self.activity:
            self.activity.label = self.label

    def preview(self, text):
        self.stream = self.clean(text)[-1600:]
        if self.activity:
            self.activity.text = self.stream

    def delta(self, text):
        if not text:
            return
        if self.activity:
            self.activity.push(text)
            self.just_streamed = True
        if self.json:
            self.emit("delta", text=self.clean(text))

    def responding(self):
        """Un résultat reçu d'un seul bloc garde son texte immédiatement disponible."""
        if self.screen:
            self.screen.answer_until = time.monotonic() + (0.35 if self.just_streamed else 0.9)

    def stop_busy(self):
        if self.live:
            self.live.stop()
            self.live = None
        if self.activity:
            self.activity = None
            if self.screen:
                self.screen.poke()

    def confirm(self, text):
        self.stop_busy()
        if not self.interactive:
            self.warn("Confirmation impossible en mode non interactif. Action refusée.")
            return False
        if self.screen:
            try:
                reply = self.screen.prompt("confirm", self.clean(text))
                return bool(reply and reply.strip().lower() in ("o", "oui", "y", "yes"))
            except (KeyboardInterrupt, EOFError):
                return False
        self.console.print(Text("  " + self.clean(text), style="bold " + self.amber))
        try:
            from prompt_toolkit import prompt

            return prompt("  Autoriser ? [o/N] ").strip().lower() in ("o", "oui", "y", "yes")
        except (KeyboardInterrupt, EOFError):
            return False

    def ask(self, label, *, secret=False, default=""):
        if not self.interactive:
            raise Problem("Cette action requiert un terminal interactif.")
        if self.screen:
            value = self.screen.prompt("ask", label, default, secret) or ""
        else:
            from prompt_toolkit import prompt

            value = prompt("  " + label + "  ", is_password=secret, default=default)
        return value if secret else value.strip()

    def offer_archive(self, path, archive):
        """Le fichier local est déjà disponible sur l’ordinateur."""

    def pick(self, title, rows, *, selected="", search=""):
        if not self.interactive:
            self.table(("Choix", "Description"), [(r[0], r[1]) for r in rows])
            return None
        if self.screen:
            return self.screen.choose(title, rows, selected, search)
        from .editor import choose

        return choose(self, title, rows, selected, search)

    def read(self, app):
        if not self.interactive:
            line = sys.stdin.readline()
            if not line:
                raise EOFError
            return line.rstrip("\r\n")
        if self.screen:
            draft = app.draft
            app.draft = ""
            return self.screen.prompt("read", initial=draft)
        if self.editor is None:
            from .editor import Editor

            self.editor = Editor(app)
        return self.editor.read()
