"""Sélection locale et prévisualisation. Aucun effet de bord avant Entrée."""

from __future__ import annotations

from dataclasses import dataclass

from .common import Problem
from .motion import OBJECTS, PHASES
from .palette import available, custom, fold, parse_choice, pigment, resolve


@dataclass
class Choice:
    value: str
    label: str
    paint: object = None
    search: str = ""


class Picker:
    def __init__(self, mode, settings, base, items=(), selected="", tab=0, search=""):
        self.mode = mode
        self.settings = settings
        self.base = base
        self.preview = base
        self.phase = list(PHASES)[tab]
        self.tab = tab
        self.query = ""
        self.rows = []
        self.index = 0
        self.selected = selected
        self.items = [Choice(str(k), str(v)) for k, v in items]
        self.palettes = available(settings)
        self.colors = list(self.palettes.values())
        self.refresh(search, initial=True)

    def tabs(self, compact=False):
        if self.mode == "theme":
            if compact:
                return ["Thèmes", "Primaire", "Secondaire"]
            return ["Palettes", "Principale", "Secondaire"]
        if compact:
            return ["Accueil", "Pensée", "Texte", "Outils"]
        return list(PHASES.values())

    def change_tab(self, step):
        self.base = self.preview
        self.tab = (self.tab + step) % len(self.tabs())
        self.refresh("", initial=True)

    def refresh(self, text, *, initial=False):
        self.query = text
        query = fold(text.strip())
        rows = []
        if self.mode == "theme":
            if not self.tab:
                rows = [Choice(p.name, p.title, p, p.group) for p in self.colors]
                self.selected = self.settings.theme
                if query:
                    try:
                        preview = parse_choice(query, self.settings)
                        if (match := resolve(query, self.palettes)) and query not in self.palettes:
                            query = match.name
                        if preview.group == "Perso" and query not in self.palettes:
                            rows = [
                                Choice(preview.name, preview.primary + " + " + preview.secondary, preview)
                            ]
                            query = ""
                    except Problem:
                        pass
            else:
                first = self.tab == 1
                chosen = self.base.primary if first else self.base.secondary

                def build(ink, label, keywords=""):
                    test = (
                        custom("personnel", ink, self.base.secondary)
                        if first
                        else custom("personnel", self.base.primary, ink)
                    )
                    return Choice(ink, label, test, keywords + " " + ink)

                selections = {}
                for p in self.colors:
                    if p.group != "Duos":
                        selections.setdefault(p.primary, p.title)
                for p in self.colors:
                    selections.setdefault(p.secondary, p.title.split(" · ")[0] + " clair")
                selections.setdefault(chosen, chosen)
                rows = [build(ink, title) for ink, title in selections.items()]
                if query:
                    try:
                        ink = pigment(query, self.palettes)
                        if query.startswith("#") or ink not in selections:
                            rows = [build(ink, ink.upper())]
                            query = ""
                    except Problem:
                        pass
                self.selected = chosen
        elif self.mode == "motion":
            self.phase = list(PHASES)[self.tab]
            self.selected = self.settings.motifs.get(self.phase, "auto")
            rows = [Choice("auto", "Automatique")]
            rows += [
                Choice(k, k.replace("noeud", "nœud").replace("helice", "hélice").capitalize(), None, v)
                for k, v in OBJECTS.items()
            ]
        else:
            rows = self.items
        terms = query.split()
        if terms:

            def match(row):
                raw = fold(" ".join([row.value, row.label, row.search]))
                return all(t in raw for t in terms)

            rows = [row for row in rows if match(row)]
            rows.sort(
                key=lambda row: (
                    row.value != query,
                    not fold(row.label).startswith(query) and not fold(row.value).startswith(query),
                )
            )
        self.rows = rows
        self.index = (
            next((i for i, row in enumerate(rows) if row.value == self.selected), 0) if initial else 0
        )
        self.sync()

    def move(self, step):
        n = len(self.rows)
        if not n:
            return
        self.index = (self.index + step) % n if abs(step) == 1 else max(0, min(self.index + step, n - 1))
        self.sync()

    def sync(self):
        self.preview = (self.rows[self.index].paint if self.rows else None) or self.base

    def result(self):
        if not self.rows:
            return None
        if self.mode == "theme":
            return self.preview
        if self.mode == "motion":
            return self.phase, self.rows[self.index].value
        return self.rows[self.index].value
