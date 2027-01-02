"""Éditeur à complétion contextuelle et sélecteur filtrable, sans écran alternatif."""

from __future__ import annotations

import os
import re
import time

from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.filters import Condition, completion_is_selected, has_completions
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.styles import Style

from . import browser, cyber
from .common import redact
from .models import DEEPSEEK, MODELS, PROVIDERS, VERCEL, efforts, provider_for
from .palette import available
from .permissions import MODES
from .ui import PETS


def plugin_hint(text):
    if not re.match(r"^/plugins (add|install|create|update)( |$)", text, re.I):
        return ""
    if re.search(r"\s--i(\s|$)", text):
        return " consignes d’installation" if text.rstrip().endswith(" --i") else ""
    return "  [--i consignes d’installation facultatives]"


def cycle_agent(app, direction):
    """Parcourir aussi les profils Markdown, sans envoyer ni effacer la saisie."""
    modes = list(app.ext.agents)
    if not app.s.pending:
        app.s.agent = modes[(modes.index(app.s.agent) + direction) % len(modes)]
        app.ui.title(app.s)
    return app.s.agent


def depth(ui):
    return ColorDepth.DEPTH_1_BIT if ui.plain or "NO_COLOR" in os.environ else ColorDepth.TRUE_COLOR


def choose(ui, title, entries, selected="", search=""):
    if not entries:
        ui.info("Aucun choix disponible.")
        return None
    data = [(str(k), ui.clean(k), ui.clean(v)) for k, v in entries]
    term = search
    active = 0
    size = max(3, min(12, ui.console.height - 7))

    def matches():
        tokens = term.casefold().split()
        return [r for r in data if all(t in (r[1] + " " + r[2]).casefold() for t in tokens)]

    active = next((i for i, r in enumerate(matches()) if r[0] == selected), 0)

    def render():
        filtered = matches()
        n = len(filtered)
        width = max(25, ui.console.width - 5)
        keywidth = min(max(len(row[1]) for row in data) + 2, max(12, width // 2))
        lines = [
            ("bold " + ui.a, "  ◆ " + ui.clean(title) + "  "),
            ("", term + "▏"),
            (ui.muted, f"  {n}/{len(data)}\n"),
        ]
        start = min(max(0, active - size // 2), max(0, n - size))
        for i, row in enumerate(filtered[start : start + size], start):
            name = row[1] if len(row[1]) <= keywidth else row[1][: keywidth - 1] + "…"
            line = ("› " if active == i else "  ") + name.ljust(keywidth) + " " + row[2]
            lines.append(
                (
                    "reverse bold" if active == i else ui.light if row[0] == selected else "",
                    "  " + line[:width] + "\n",
                )
            )
        if not n:
            lines.append((ui.amber, "    Aucun résultat\n"))
        lines.append((ui.muted, "  ↑↓ naviguer   Entrée choisir   Échap fermer   Tape pour filtrer"))
        return lines

    keys = KeyBindings()

    @keys.add("up")
    @keys.add("down")
    @keys.add("pageup")
    @keys.add("pagedown")
    @keys.add("c-n")
    @keys.add("c-p")
    def move(event):
        nonlocal active
        step = {"up": -1, "down": 1, "pageup": -size, "pagedown": size, "c-n": 1, "c-p": -1}[
            event.key_sequence[0].key
        ]
        n = max(1, len(matches()))
        active = (active + step) % n if abs(step) == 1 else max(0, min(active + step, n - 1))

    @keys.add("enter")
    def accept(event):
        result = matches()
        if result:
            event.app.exit(result=result[active][0])

    @keys.add("escape", eager=True)
    @keys.add("c-c")
    @keys.add("c-d")
    def cancel(event):
        event.app.exit(result=None)

    @keys.add("backspace")
    @keys.add("c-u")
    @keys.add(Keys.Any)
    @keys.add(Keys.BracketedPaste)
    def type_text(event):
        nonlocal term, active
        key = event.key_sequence[0].key
        if key in ("c-h", "backspace"):
            term = term[:-1]
        elif key == "c-u":
            term = ""
        elif event.data.isprintable():
            term = (term + event.data)[:150]
        active = 0

    window = Window(
        FormattedTextControl(render, focusable=True, show_cursor=False),
        wrap_lines=False,
        height=lambda: min(len(matches()) or 1, size) + 2,
        dont_extend_height=True,
    )
    app = Application(layout=Layout(window), key_bindings=keys, erase_when_done=True, color_depth=depth(ui))
    app.ttimeoutlen = 0.07
    return app.run()


class CommandHistory(InMemoryHistory):
    def append_string(self, string):
        if redact(string) == string and not re.match(r"^/(?:connect|login|auth|keys?)\b", string, re.I):
            super().append_string(string)


# Commandes dont l’argument est une valeur (modèle, thème, agent) et non un verbe.
VALUE_COMMANDS = {"model", "spawn", "parallel", "subagents", "side", "agent"}


class Suggestions(Completer):
    def __init__(self, app):
        self.app = app
        self.files = []
        self.refreshed = 0
        self.folder = None

    def get_completions(self, document, complete_event):
        value = document.text_before_cursor
        app = self.app
        if value.startswith("/") and " " not in value:
            term = value[1:].lower()
            for name, description in app.registry.suggestions(app, term):
                yield Completion(
                    "/" + name, start_position=-len(value), display="/" + name, display_meta=description
                )
            return
        if value.startswith("/"):
            base, _, arg = value[1:].partition(" ")
            canonical = app.registry.canonical(base)
            if canonical == "connect" and len(arg.split()) > 1:
                return
            choices = {
                "model": app.models_seen
                or list(
                    dict.fromkeys(
                        [
                            *(m for m in app.cfg.recent_models if provider_for(m) == app.client.provider),
                            *{"deepseek": DEEPSEEK, "vercel": VERCEL}.get(app.client.provider, MODELS),
                        ]
                    )
                ),
                "connect": [*PROVIDERS, "session", "status"],
                "provider": list(PROVIDERS),
                "browser": [
                    *browser.LOCAL,
                    *browser.ACTIONS,
                    "task",
                    *("start " + name for name in browser.NAMES),
                ],
                "cyber": list(cyber.ACTIONS),
                "harness": ["run", "export"],
                "keys": ["list", "add", "add session", "test", "move", "remove", "export", *PROVIDERS],
                "update": ["status", "check", "now", "on", "off"]
                + (["main", "stable"] if app.updates.linux else []),
                "logout": list(PROVIDERS),
                "agent": list(app.ext.agents),
                "terminal": list(app.ext.agents),
                "spawn": list(app.ext.agents),
                "parallel": list(app.ext.agents),
                "theme": [
                    *available(app.cfg),
                    "mix",
                    "primary",
                    "secondary",
                    "save",
                    "reset",
                    "duos",
                    "list",
                ],
                "animations": [
                    "demo",
                    "veille",
                    "accueil",
                    "réflexion",
                    "réponse",
                    "outils",
                    "calme",
                    "normal",
                    "rapide",
                    "reset",
                ],
                "pet": list(PETS),
                "eco": ["on", "off", "status"],
                "window": ["soonest", "2h", "8h"],
                "continu": ["on", "off", "status", "pause", "renew"],
                "budget": ["tokens", "usd", "off"],
                "usage": ["last", "project", "all", "key", "keys"],
                "effort": efforts(app.s.model, app.client, local=True) if canonical == "effort" else (),
                "permission": [*MODES, "status"],
                "goal": ["status", "pause", "resume", "clear", "done"],
                "mcp": ["list", "add", "connect", "disconnect", "login", "remove", "tools", "call"],
                "skills": list(app.ext.skills),
                "presets": list(app.cfg.presets),
                "diff": ["turn", "staged", "head", "branch"],
                "config": [
                    "model",
                    "effort",
                    "reasoning_summary",
                    "theme",
                    "pet",
                    "max_steps",
                    "shell_timeout",
                    "context_chars",
                    "max_output_tokens",
                ],
            }
            if canonical == "model" and app.client.provider == "vercel" and app.client.key:
                access = app.client.access(local=True)
                choices["model"] = access.ids if access else ["refresh"]
            if canonical in (
                "persistent",
                "fast",
                "raw",
                "remote",
                "privacy",
                "vim",
                "timestamps",
                "web",
            ):
                choices[canonical] = ["on", "off"]
            if canonical == "plugins" and plugin_hint(value) and arg.endswith((" -", " --")):
                yield Completion(
                    "--i ",
                    start_position=-len(arg.split()[-1]),
                    display_meta="Consignes d’installation facultatives",
                )
                return
            if canonical == "plugins" and not arg.startswith(("add ", "install ", "create ")):
                choices["plugins"] = ["add", "list", "update", "enable", "disable"] + [
                    op + " " + name for op in ("update", "enable", "disable") for name in app.ext.plugins
                ]
            # Les sous-commandes documentées par le registre s'ajoutent aux valeurs de contexte,
            # sauf pour les commandes qui complètent des valeurs (modèles, thèmes, agents…).
            options = list(choices.get(canonical, ()))
            if " " not in arg and canonical not in VALUE_COMMANDS:
                options = list(dict.fromkeys([*app.registry.verbs(canonical), *options]))
            if options:
                for candidate in options:
                    if arg.lower() in candidate.lower():
                        yield Completion(candidate, start_position=-len(arg))
                return
        match = re.search(r'(?:^|\s)@("[^"]*|[^\s"]*)$', value)
        if match:
            arg = match.group(1)
        elif value.lower().startswith(("/mention ", "/read ")):
            arg = value.partition(" ")[-1]
        else:
            return
        if time.monotonic() - self.refreshed > 6 or self.folder != app.ws.root:
            self.files = list(app.ws.files(limit=3000))
            self.folder = app.ws.root
            self.refreshed = time.monotonic()
        term = arg.lower().lstrip('"').replace("\\", "/")
        for rel in self.files:
            if term in rel.lower():
                label = f'"{rel}"' if " " in rel else rel
                yield Completion(label, start_position=-len(arg), display=rel)


class Editor:
    def __init__(self, app):
        self.app = app
        ui = app.ui
        keys = KeyBindings()

        @keys.add("escape", "enter")
        def newline(e):
            e.current_buffer.insert_text("\n")

        can_switch = ~has_completions & Condition(
            lambda: not app.s.pending and self.session.default_buffer.document.line_count == 1
        )

        @keys.add("up", filter=can_switch)
        @keys.add("down", filter=can_switch)
        def switch_agent(e):
            cycle_agent(app, -1 if e.key_sequence[0].key == "up" else 1)

        @keys.add("c-up")
        def previous(e):
            e.current_buffer.history_backward()

        @keys.add("c-down")
        def following(e):
            e.current_buffer.history_forward()

        @keys.add("tab", filter=has_completions)
        def use(e):
            b = e.current_buffer
            state = b.complete_state
            if state and state.completions:
                c = state.current_completion or state.completions[0]
                b.apply_completion(c)
                if b.text.startswith("/") and not b.text.endswith(" "):
                    b.insert_text(" ")

        @keys.add("enter", filter=completion_is_selected)
        def run_selected(e):
            e.current_buffer.validate_and_handle()

        @keys.add("escape", filter=has_completions)
        def dismiss(e):
            e.current_buffer.cancel_completion()

        @keys.add("c-l")
        def clear(e):
            e.app.renderer.clear()

        for cmd, key in app.cfg.keymap.items():

            def quick(e, command=cmd):
                if command not in ("new", "sessions") and e.current_buffer.text:
                    app.draft = e.current_buffer.text
                e.app.exit(result="/" + command)

            try:
                keys.add(key)(quick)
            except ValueError:
                ui.warn(f"Touche inconnue ignorée · {key}")
        style = Style.from_dict(
            {
                "completion-menu": "bg:" + ui.palette.panel + " " + ui.light,
                "completion-menu.completion": "bg:" + ui.palette.panel + " " + ui.a,
                "completion-menu.completion.current": "bg:"
                + ui.palette.active
                + " "
                + ui.palette.focus
                + " bold",
                "completion-menu.meta.completion": "bg:" + ui.palette.panel + " " + ui.muted,
                "completion-menu.meta.completion.current": "bg:" + ui.palette.active + " " + ui.light,
                "scrollbar.background": "bg:" + ui.palette.border,
                "scrollbar.button": "bg:" + ui.b,
                "bottom-toolbar": "noreverse " + ui.muted,
                "prompt": "bold " + ui.a,
                "placeholder": "italic " + ui.muted,
            }
        )
        if not hasattr(ui, "history"):
            ui.history = CommandHistory()
        self.session = PromptSession(
            message=self.prompt,
            style=style,
            history=ui.history,
            enable_open_in_editor=True,
            completer=Suggestions(app),
            complete_while_typing=True,
            reserve_space_for_menu=6,
            key_bindings=keys,
            bottom_toolbar=self.status if not ui.plain and app.cfg.statusline != "off" else None,
            placeholder=[("class:placeholder", "Décris ta tâche ou tape /")] if not ui.plain else "",
            prompt_continuation=lambda width, *_: [(ui.muted, "  · ".ljust(width))],
            color_depth=depth(ui),
            editing_mode=EditingMode.VI if app.cfg.vim else EditingMode.EMACS,
            complete_in_thread=True,
        )
        self.session.app.ttimeoutlen = 0.12

    def prompt(self):
        ui = self.app.ui
        if ui.plain:
            return "asclii> "
        return [("bold " + ui.a, "  ❯ ")]

    def status(self):
        a = self.app
        if hint := plugin_hint(self.session.default_buffer.text):
            return [(a.ui.muted, hint)]
        s = a.s
        fields = {
            "agent": s.agent,
            "model": s.model,
            "mode": "Continu 24 h"
            if s.continuous or s.pending.get("continu")
            else "Persistent 24 h"
            if s.persistent
            else s.effort,
            "permissions": {
                "ask": "confirmer",
                "read": "lecture",
                "auto": "édition auto",
                "full": "accès complet",
            }[a.permission]
            if a.ext.agents[s.agent][2]
            else "lecture",
            "cwd": s.root.name,
            "id": s.short,
            "branch": a.branch,
        }
        bits = [fields[f] for f in a.cfg.statusline.split() if f in fields and fields[f]]
        if a.attachments:
            bits.append(f"{len(a.attachments)} pièce(s)")
        if s.goal_status == "active":
            bits.append("objectif")
        if s.pending:
            bits.append("/continue")
        if not a.client.key:
            bits.append("/connect")
        from .views import with_context

        return with_context(
            a,
            a.ui.palette,
            max(1, a.ui.console.width - 1),
            [(a.ui.muted, "  " + a.ui.clean("  ·  ".join(bits)))],
        )

    def read(self):
        text = self.app.draft
        self.app.draft = ""
        return self.session.prompt(default=text)
