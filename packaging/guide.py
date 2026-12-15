"""Regénère le catalogue d'aide depuis les mêmes définitions que le terminal."""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from asclii.commands import load_commands  # noqa: E402


def reference():
    reg = load_commands()
    rows = defaultdict(list)
    for name, c in sorted(reg.commands.items()):
        syntax = ("/" + name + " " + c.usage).strip().replace("|", r"\|")
        aliases = " ".join(f"{chr(96)}/{x}{chr(96)}" for x in c.aliases)
        rows[c.group].append(f"| {chr(96)}{syntax}{chr(96)} | {c.help} | {aliases or '—'} |")
    output = [
        "# Commandes ASCLII",
        "",
        f"Le terminal propose **{len(reg.commands)} commandes** et **{len(reg.lookup) - len(reg.commands)} alias**. Tape / pour filtrer, puis Tab pour compléter. La commande /help nom affiche la syntaxe détaillée.",
        "",
        "Les crochets signalent les arguments facultatifs. Les commandes personnelles s’ajoutent à cette liste.",
        "",
    ]
    for group in (
        "Système",
        "Fournisseurs",
        "Agents",
        "Projet",
        "Sessions",
        "Sécurité",
        "Terminal",
        "Extensions",
        "Médias et données",
    ):
        output.extend(
            [
                "## " + group,
                "",
                "| Commande | Fonction | Alias |",
                "| --- | --- | --- |",
                *rows.pop(group),
                "",
            ]
        )
    if rows:
        raise ValueError(f"Groupes non classés · {list(rows)}")
    output.extend(
        [
            "## Compatibilité",
            "",
            "Les noms s’appuient sur les références [Codex CLI](https://learn.chatgpt.com/docs/developer-commands#built-in-slash-commands) et [Kilo CLI](https://kilo.ai/docs/code-with-ai/platforms/cli). Le test d’inventaire compare les commandes et les alias au relevé du 15 décembre 2026.",
            "",
            "Les commandes qui dépendent d’un service externe ont une portée propre à ASCLII. Le [guide d’utilisation](../README.md) précise ces différences.",
            "",
        ]
    )
    return "\n".join(output)


if __name__ == "__main__":
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "commandes.md").write_text(reference(), encoding="utf-8", newline="\n")
