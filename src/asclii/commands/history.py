"""Repères d'édition et limites de travail d'une session."""

from __future__ import annotations

from ..common import Problem, fingerprint, identifier, json_string, split_first, timestamp
from . import command
from .verbs import DETAILS


def cursor(turns):
    return {"count": len(turns), "digest": fingerprint(json_string(turns).encode())}


@command(
    "checkpoint",
    "Sessions",
    "Poser un repère avant une série d’éditions",
    "",
    "[nom | list | remove nom]",
    detail=DETAILS["checkpoint"],
)
def checkpoint(a, arg, key):
    a.idle()
    op, tail = split_first(arg)
    if op in ("", "list"):
        a.ui.table(
            ("Repère", "Tour", "Date"),
            [
                (name, row["count"], row["at"][:16].replace("T", " "))
                for name, row in a.s.checkpoints.items()
            ],
        )
        a.ui.info("/checkpoint avant-refonte pour enregistrer la position actuelle.")
        return
    if op in ("remove", "delete"):
        if tail not in a.s.checkpoints:
            raise Problem("Repère inconnu.")
        a.s.checkpoints.pop(tail)
        a.saved()
        a.ui.ok("Repère retiré.")
        return
    name = identifier(arg)
    if name in a.s.checkpoints:
        raise Problem("Ce repère existe déjà.")
    a.s.checkpoints[name] = {**cursor(a.s.turns), "at": timestamp()}
    a.saved()
    a.ui.ok(f"Repère {name} · tour {len(a.s.turns)} · /restore {name}")


@command(
    "restore",
    "Sessions",
    "Revenir à un repère sans écraser d’éditions externes",
    "",
    "[nom]",
    detail=DETAILS["restore"],
)
def restore(a, arg, key):
    a.idle()
    if not arg:
        arg = a.ui.pick(
            "Restaurer un repère",
            [(name, "Tour " + str(row["count"])) for name, row in a.s.checkpoints.items()],
        )
        if not arg:
            return
    point = a.s.checkpoints.get(arg)
    if not point:
        raise Problem("Repère absent. Consulte /checkpoint.")
    n = point["count"]
    if n > len(a.s.turns) or point["digest"] != cursor(a.s.turns[:n])["digest"]:
        raise Problem("Le fil a divergé depuis ce repère. Aucun fichier modifié.")
    batch = a.s.turns[n:]
    if not batch:
        a.ui.info("Déjà à ce repère.")
        return
    changes = [c for t in batch for c in t.get("changes", [])]
    if changes and a.permission == "read":
        raise Problem("Lecture seule. Passe à /permission ask avant la restauration.")
    names = list(dict.fromkeys(c["path"] for c in changes))
    if names:
        a.ui.info("\n".join(names))
    if not a.approve(
        f"Annuler {len(batch)} tour(s) et restaurer {len(names)} fichier(s) ? Les effets de shell et MCP sont conservés."
    ):
        return
    a.ws.apply(changes, reverse=True)
    a.s.undone.extend(reversed(batch))
    del a.s.turns[n:]
    if a.s.compacted > n:
        a.s.summary = ""
        a.s.compacted = 0
    a.s.progress = ""
    a.saved()
    if a.ui.screen:
        a.ui.screen.sync_session()
    a.ui.ok("Repère restauré. /redo rétablit un tour à la fois.")


@command("todos", "Agents", "Retrouver le dernier plan présenté par l’agent", "")
def progress(a, arg, key):
    if a.s.goal:
        a.ui.info("Objectif · " + a.s.goal)
    if a.s.progress:
        a.ui.answer(a.s.progress)
    elif a.s.pending:
        a.ui.info("\n".join(a.s.pending.get("steps", [])[-20:]) or "En attente de la première étape.")
    elif a.s.turns:
        a.ui.info("\n".join(a.s.turns[-1].get("steps", [])) or "Aucune action enregistrée au dernier tour.")
    else:
        a.ui.info("Aucune étape enregistrée. /plan suivi d’une demande pour commencer.")


@command(
    "budget",
    "Fournisseurs",
    "Régler les pauses par appels, tokens et coût estimé de cette session",
    "",
    "[nombre | tokens N | usd montant | off]",
    detail=DETAILS["budget"],
)
def budget(a, arg, key):
    from ..meter import dollars, limits, set_budget

    if arg:
        if arg.isdigit():
            a.registry.execute(a, "/config max_steps " + arg)
        else:
            unit, amount = split_first(arg)
            set_budget(a.s, unit, amount)
            a.saved()
    rows = [("Limite d’appels", a.cfg.max_steps or "aucune")]
    for unit, v in limits(a.s).items():
        rows.append(
            ("Reste avant pause", f"{max(0, v)} tokens" if unit == "tokens" else dollars(max(0, v)))
        )
    a.ui.table(("Budget", "Seuil"), rows)
    if a.cfg.max_steps:
        a.ui.info("/budget 0 pour continuer sans pause liée au nombre d’appels.")
    a.ui.info(
        "La vérification se fait entre deux appels. Une requête déjà engagée peut dépasser un seuil. /continue reprend une tâche suspendue."
    )
    if not limits(a.s):
        a.ui.info("Aucun seuil monétaire ou de tokens. Exemple  /budget usd 0.50")


@command("retry", "Sessions", "Reprendre un tour ou répéter la dernière demande sans pièces jointes", "")
def retry(a, arg, key):
    if a.s.pending:
        return a.ask(resume=True)
    if not a.s.turns:
        raise Problem("Aucune demande précédente.")
    last = a.s.turns[-1]
    if last.get("attachments"):
        raise Problem(
            "Le tour contient des pièces jointes. Joins leur version actuelle avant de reformuler."
        )
    if not a.approve("Renvoyer cette demande et facturer un nouveau tour ?\n" + last["user"][:800]):
        return
    if "plugin" in last:
        return a.execute(last["user"])
    return a.ask(last["user"])
