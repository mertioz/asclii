"""Le registre est partagé par l'aide, l'autocomplétion et l'exécution."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass

from ..common import Problem
from ..extensions import Program

# Un mot-clé de sous-commande : minuscules et tirets, sans espace ni crochets.
PLAIN = re.compile(r"^[a-z][a-z-]*$")


@dataclass(frozen=True)
class Command:
    name: str
    group: str
    help: str
    usage: str
    aliases: tuple[str, ...]
    fn: Callable
    # Lignes (syntaxe, effet) des sous-commandes, affichées par /help nom et rappelées à l’usage.
    detail: tuple[tuple[str, str], ...] = ()


class Registry:
    shown = False

    def __init__(self):
        self.commands = {}
        self.lookup = {}

    def add(self, name, group, description, aliases="", usage="", detail=()):
        def register(func):
            item = Command(name, group, description, usage, tuple(aliases.split()), func, tuple(detail))
            for key in (name, *item.aliases):
                if key in self.lookup:
                    raise RuntimeError(f"Commande dupliquée {key}")
                self.lookup[key] = item
            self.commands[name] = item
            return func

        return register

    def canonical(self, key):
        item = self.lookup.get(key)
        return item.name if item else key

    def suggestions(self, app, term):
        priority = [
            "connect",
            "theme",
            "animations",
            "model",
            "help",
            "agent",
            "effort",
            "persistent",
            "continu",
            "plan",
            "review",
            "sessions",
            "diff",
            "permission",
            "status",
            "exit",
        ]
        pinned = {self.canonical(k) for k in priority}
        ordered = [*priority, *sorted(k for k in self.commands if k not in pinned)]
        extra = {
            k: "Plugin · " + v.folder.name if isinstance(v, Program) else "Commande Markdown"
            for k, v in app.ext.commands.items()
        }
        extra.update(dict.fromkeys(app.cfg.presets, "Préréglage"))
        entries = [(key, self.lookup[key].help) for key in ordered]
        # Une seule ligne par action, même quand son alias correspond au filtre.
        if term:
            entries = [
                (
                    next((k for k in self.commands[key].aliases if k.startswith(term)), key)
                    if not key.startswith(term)
                    else key,
                    description,
                )
                for key, description in entries
            ]
        entries.extend((k, v) for k, v in extra.items() if k not in self.lookup)
        for k, v in entries:
            if k.startswith(term):
                yield k, v
        if term:
            for k, v in entries:
                if not k.startswith(term) and term in k + " " + v.lower():
                    yield k, v

    def verbs(self, name):
        """Mots-clés de sous-commande, tirés du détail : sans crochets, c’est un mot-clé."""
        item = self.lookup.get(name)
        if not item:
            return []
        words = []
        for usage, _ in item.detail:
            usage = usage.strip()
            if usage.startswith("["):
                continue
            terms = [term.strip() for term in usage.split("|")]
            # « on | off » : chaque terme est un mot-clé à part entière.
            if all(PLAIN.match(term) for term in terms):
                words.extend(terms)
                continue
            lead = usage.split()[0]
            if PLAIN.match(lead):
                words.append(lead)
        return list(dict.fromkeys(words))

    def remind(self, app, item):
        """Rappelle les sous-commandes après chaque usage, pour ne pas les oublier."""
        # /help montre déjà le détail : inutile de le répéter derrière.
        if item.detail and item.name != "help":
            self.shown = True
            app.ui.table(("Après /" + item.name, "Ce que ça fait"), item.detail, kind="help")

    def execute(self, app, text):
        parts = text[1:].strip().split(maxsplit=1)
        key = parts[0].lower() if parts else "help"
        args = parts[1].strip() if len(parts) > 1 else ""
        if len(key) > 100:
            raise Problem(
                "Nom de commande trop long. Commence le texte par // pour envoyer une barre oblique."
            )
        if item := self.lookup.get(key):
            self.shown = False
            result = item.fn(app, args, key)
            # Une commande qui a déjà rappelé un autre tableau n’en reçoit pas un second.
            if not self.shown:
                self.remind(app, item)
            return result
        if key in app.cfg.presets:
            return app.run_preset(key, args)
        if isinstance(app.ext.commands.get(key), Program):
            box = app.toolbox("code")
            result = box.run_plugin(key, args)
            app.ui.tool_result(result)
            return result
        if key in app.ext.commands:
            return app.ask(app.ext.custom(key, args))
        swapped = [key[:i] + key[i + 1] + key[i] + key[i + 2 :] for i in range(len(key) - 1)]
        matches = [name for name in swapped if name in self.lookup]
        matches.extend(difflib.get_close_matches(key, self.lookup, n=3, cutoff=0.45))
        match = list(dict.fromkeys(matches))[:2]
        raise Problem(
            f"Commande /{key} inconnue. "
            + ("Essaie /" + " ou /".join(match) if match else "Consulte /help.")
        )


registry = Registry()
command = registry.add


def load_commands():
    import importlib

    for module in (
        "account",
        "agents",
        "automation",
        "campaign",
        "conversation",
        "extras",
        "history",
        "preferences",
        "project",
        "special",
    ):
        importlib.import_module(f"{__name__}.{module}")
    return registry
