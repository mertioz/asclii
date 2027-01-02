"""Pilotage local et consultation des observations du moteur."""

from __future__ import annotations

import json

from .. import cyber, harness
from ..browser import ACTIONS, LOCAL, OBSERVE
from ..common import Problem, atomic_write, clip, split_first, unquote
from . import command
from .verbs import DETAILS


@command(
    "browser",
    "Extensions",
    "Piloter des fenêtres et onglets Chromium",
    "",
    "[list | start nom | attach port | open URL | window URL | tabs | use id | snapshot | action | stop]",
    detail=DETAILS["browser"],
)
def browser(a, arg, key):
    op, tail = split_first(arg)
    if not op:
        a.ui.info("/browser start brave · /browser open https://example.org · /browser window URL")
        a.ui.info("/browser tabs · /browser use id · /browser snapshot · /browser click référence")
        a.ui.info("/browser fill référence texte · /browser press Enter · /browser expect texte")
        a.ui.info("Actions · " + ", ".join((*ACTIONS, *LOCAL)))
        a.ui.info("Indique ta tâche dans le fil ou avec /browser task suivi de la demande.")
        return
    if op == "task" and tail:
        return a.ask("Avec le navigateur Chromium, " + tail)
    if a.permission == "read" and op not in ("list", "stop"):
        raise Problem("Navigation indisponible en lecture seule.")
    if op not in OBSERVE and op != "list":
        a.idle()
    tab, target, value = "", tail, ""
    if op in ("use", "close"):
        tab, target = tail, ""
    elif op in ("fill", "select", "upload", "download", "drag", "point"):
        target, _, value = tail.partition(" ")
    elif op in ("scroll", "screenshot", "expect"):
        target, value = "", tail
    elif op == "press":
        target, _, value = tail.partition(" ")
        if not value:
            target, value = "", tail
    a.ui.busy("Navigateur · " + op)
    try:
        result = a.browser.run(a.ws, op, tab, target, value, manual=True)
    finally:
        a.ui.stop_busy()
    a.ui.info(clip(result, 16000))
    return result


@command(
    "cyber",
    "Projet",
    "Inventaires et rapports de sécurité locaux",
    "",
    "[action [chemin] [--option nom ou fichier] [--out rapport.json]]",
    detail=DETAILS["cyber"],
)
def security(a, arg, key):
    action, tail = split_first(arg)
    if not action:
        a.ui.info("Analyses locales · " + ", ".join(cyber.ACTIONS))
        a.ui.info("/cyber audit . · /cyber sbom . --out composants.json")
        a.ui.info("/cyber baseline . --option avant · /cyber diff . --option avant")
        a.ui.info("/cyber indicators dossier --option liste.txt · /cyber logs journal.log")
        return
    rest, _, output = (" " + tail).partition(" --out ")
    target, _, option = rest.partition(" --option ")
    if a.permission == "read" and (output or action == "baseline"):
        raise Problem("Écriture indisponible en lecture seule.")
    result = cyber.report(
        a.ws,
        a.store.home,
        action,
        unquote(target.strip()) or ".",
        unquote(option.strip()),
        unquote(output.strip()),
    )
    a.ui.info(clip(result, 16000))
    return result


@command(
    "harness",
    "Agents",
    "Voir les actions, contrôles et erreurs du tour",
    "",
    "[run scénario.json | numéro | export fichier.json]",
    detail=DETAILS["harness"],
)
def report(a, arg, key):
    op, out = split_first(arg)
    if op == "run":
        harness.scenario(a, out)
        return
    if op.isdigit() and 1 <= int(op) <= len(a.s.turns):
        p = a.s.turns[int(op) - 1]
    elif op in ("", "export"):
        p = a.s.pending or a.last_run or (a.s.turns[-1] if a.s.turns else {})
    else:
        raise Problem("Utilise /harness, /harness run scénario.json ou /harness export fichier.json.")
    events = p.get("trace", [])
    if not events:
        a.ui.info("Aucune action enregistrée. /harness run scénario.json pour lancer un scénario local.")
        return
    if op == "export":
        path = a.ws.path(out)
        if path.suffix.lower() != ".json" or path.exists() or a.permission == "read":
            raise Problem("Choisis un nouveau fichier .json avec les droits d’écriture.")
        atomic_write(
            path,
            json.dumps({"model": p.get("model"), "events": events}, ensure_ascii=False, indent=2).encode(),
            exclusive=True,
        )
        a.ui.ok("Journal exporté · " + a.ws.rel(path))
        return
    stats = harness.summary(p)
    a.ui.heading(
        f"{p['model']} · {len(events)} actions · {stats['outcomes'].get('vérifié', 0)} contrôles réussis"
    )
    if stats["unchecked_files"]:
        a.ui.info(
            "Fichiers sans contrôle explicite depuis la dernière édition · "
            + ", ".join(stats["unchecked_files"])
        )
    a.ui.table(
        ("Étape", "Action", "État", "ms", "Cible"),
        [
            (str(e["step"]), e["action"], e["status"], str(e["ms"]), e.get("tab") or e.get("file", ""))
            for e in events[-60:]
        ],
    )
    if len(events) > 60:
        a.ui.info("60 dernières actions · /harness export journal.json pour tout le tour.")


@command(
    "terminal",
    "Agents",
    "Lancer des sous-agents ASCLII dans des terminaux séparés",
    "",
    "[profil demande | liste JSON | -]",
    detail=DETAILS["terminal"],
)
def terminal(a, arg, key):
    import sys

    from ..terminal_agents import batch, parse_tasks

    if not arg:
        a.ui.info("/terminal review Vérifie les tests")
        a.ui.info('asclii --json terminal -  ·  entrée JSON  [{"agent":"code","task":"Ajoute un test"}]')
        return
    a.idle()
    if arg == "-":
        if sys.stdin.isatty():
            raise Problem("L’option - lit un texte ou une liste JSON depuis un tube.")
        arg = sys.stdin.read()
    tasks = parse_tasks(a, arg)
    results = batch(a, tasks)
    if a.ui.json:
        a.ui.emit("terminal_results", session=a.s.id, results=results)
    else:
        for item in results:
            a.ui.heading(item["name"] + " · " + item["session"][:8])
            if "error" in item:
                a.ui.error(item["error"])
            else:
                a.ui.answer(item["answer"])
    if not any("answer" in item for item in results):
        raise Problem("Aucun sous-agent n’a terminé. Consulte /subagents.")
    return json.dumps(results, ensure_ascii=False)
