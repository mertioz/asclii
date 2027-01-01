"""Dernière taille d’entrée connue et capacité du modèle, sans appel au fournisseur."""

from __future__ import annotations

from dataclasses import dataclass

from .models import model_info


@dataclass(frozen=True)
class ContextDisplay:
    used: int | None
    maximum: int | None

    def details(self):
        def number(n):
            return "—" if n is None else f"{n:,}".replace(",", " ")

        result = f"{number(self.used)} / {number(self.maximum)} tokens"
        if self.used is not None and self.maximum:
            pct = self.used * 100 / self.maximum
            result += " · " + ("< 0,01" if 0 < pct < 0.005 else f"{pct:.2f}".replace(".", ",")) + " %"
        elif not self.maximum:
            result += " · capacité inconnue"
        return result

    def bar(self, width, ascii_only=False):
        """Deux segments colorables. Un huitième de bloc pour les petites requêtes."""
        if width <= 0:
            return "", ""
        if self.used is None or not self.maximum:
            return "", ("." if ascii_only else "·") * width
        scale = 1 if ascii_only else 8
        units = round(width * scale * self.used / self.maximum)
        if 0 < self.used < self.maximum:
            units = max(1, min(units, width * scale - 1))
        full, eighths = divmod(min(width * scale, units), scale)
        left = ("#" if ascii_only else "█") * full
        if eighths:
            left += " ▏▎▍▌▋▊▉"[eighths]
        return left, ("-" if ascii_only else "░") * (width - len(left))


def context_display(session):
    info = model_info(session.model)
    maximum = info.get("window") or info.get("input")
    usage = session.last_usage
    used = usage.get("input")
    # Les anciennes sessions ne contiennent pas le modèle dans le relevé.
    previous = (
        session.pending if session.pending.get("count") else (session.turns[-1] if session.turns else {})
    )
    if not usage and not session.turns and not session.pending:
        used = 0
    elif (
        usage.get("context_model", previous.get("model", session.model)) != session.model
        or (usage.get("missing_usage") and not used)
        or type(used) is not int
        or used < 0
    ):
        used = None
    return ContextDisplay(used, maximum)
