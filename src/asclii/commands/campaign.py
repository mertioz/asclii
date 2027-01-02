"""Campagne d’évaluation adverse locale : périmètre, constats et griefs vérifiés."""

from __future__ import annotations

import json

from .. import assess
from ..common import Problem, clip, split_first, unquote
from . import command

READONLY = ("status",)
# Une seule commande suffit pour cadrer : objectif, périmètre, puis constat.


@command(
    "assess",
    "Projet",
    "Campagne d’évaluation adverse locale et griefs vérifiés",
    "",
    "[objectif | cibles | note cible résultat constat | issue cible constats énoncé | retest grief | "
    "attest [objectif] | export rapport.json]",
    detail=assess.GUIDE,
)
def campaign(a, arg, key):
    action, tail = split_first(arg)
    home, ws = a.store.home, a.ws
    if not action:
        result = show(a, assess.status(ws, home))
        guide(a)
        return result
    action = assess.ALIASES.get(action.lower(), action.lower())
    if action not in assess.ACTIONS:
        # Forme courte : « objectif | cibles » cadre la campagne sans verbe.
        if "|" not in arg:
            raise Problem(
                "Action attendue · "
                + ", ".join(assess.ACTIONS)
                + " · ou « /assess objectif | cible · !motif » pour cadrer la campagne · "
                + "/help assess pour le détail."
            )
        action, tail = "open", arg
    if a.permission == "read" and action not in READONLY:
        raise Problem("Campagne indisponible en lecture seule.")
    if action == "open":
        goal, _, targets = tail.partition("|")
        assess.start(ws, home, unquote(goal.strip()), targets_of(targets))
    elif action == "scope":
        if not targets_of(tail):
            raise Problem("Cible ou motif à exclure nécessaire.")
        for target in targets_of(tail):
            if target.startswith("!"):
                assess.deny_target(ws, home, target[1:])
            else:
                assess.allow_target(ws, home, target)
    elif action == "aim":
        assess.set_aim(ws, home, unquote(tail.strip()))
    elif action == "note":
        plain, witness, _ = options(tail)
        target, rest = split_first(plain)
        outcome, detail = split_first(rest)
        record = assess.note(ws, home, unquote(target), outcome, unquote(detail), witness=witness)
        a.ui.info(f"Constat o{record['id']} · {record['target']} · {record['outcome']}")
        if record["warning"]:
            a.ui.warn(record["warning"])
    elif action == "lead":
        plain, _, parents = options(tail)
        if not parents:
            parents, plain = split_refs(plain)
        record = assess.lead(ws, home, unquote(plain), assess.refs(parents))
        a.ui.info(f"Piste l{record['id']} · {record['hypothesis']}")
    elif action == "issue":
        result = file_issue(a, ws, home, tail)
        if "duplicate" in result:
            bound = ", ".join(f"o{n}" for n in result["bound"]) or "aucun"
            improved = ", ".join(result["improved"]) or "rien"
            a.ui.info(
                f"Grief g{result['duplicate']} déjà consigné · constats ajoutés {bound} · amélioré {improved}"
            )
        else:
            a.ui.info(f"Grief g{result['id']} · {result['grade']} · {result['state']}")
            for line in result["notes"]:
                a.ui.warn(line)
    elif action == "retest":
        refs = assess.refs(split_refs(tail)[0]) or [""]
        for ref in refs:
            result = assess.retest(ws, home, ref)
            if result.get("retracted"):
                a.ui.warn(
                    f"Grief g{result['retracted']} retiré · piste {result['leads']} · objectif {result['unproven']}"
                )
            else:
                a.ui.info(f"Grief g{result['issue']} · {result['state']}")
                if result["state"] == "open":
                    a.ui.warn("Aucun témoin reproductible · le grief reste une piste.")
    elif action == "retract":
        ref, reason = split_first(tail)
        result = assess.retract(ws, home, ref, unquote(reason))
        a.ui.info(
            f"Grief g{result['retracted']} retiré · pistes {result['leads']} · objectifs {result['unproven']}"
        )
    elif action == "attest":
        first, rest = split_first(tail)
        if not first:
            aim, issues = "", ""
        elif is_refs(first):
            aim, issues = first, split_refs(rest)[0]
        else:
            aim, issues = "", split_refs(tail)[0]
        result = assess.attest(ws, home, aim, assess.refs(issues))
        a.ui.info(
            f"Objectif a{result['aim']} · griefs {result['proved_by']} · campagne terminée {result['settled']}"
        )
    elif action == "seal":
        result = assess.seal(ws, home)
        a.ui.info("Campagne scellée · " + result["sealed"])
    elif action == "export":
        result = assess.report(ws, home, unquote(tail.strip()))
        a.ui.info(clip(result, 16000))
        guide(a)
        return result
    guide(a)
    return show(a, assess.status(ws, home))


def guide(a):
    """Rappelle les verbes de campagne après chaque commande, pour ne pas les oublier."""
    a.ui.table(("Après /assess", "Ce que ça fait"), assess.GUIDE, kind="help")


def file_issue(a, ws, home, tail):
    """Le niveau est facultatif : sans lui, seuls les constats avec témoin pèsent."""
    target, rest = split_first(tail)
    kind, rest = split_first(rest)
    grade = ""
    if kind.lower() in assess.GRADES:
        grade, kind = kind.lower(), ""
    else:
        word, after = split_first(rest)
        if word.lower() in assess.GRADES:
            grade, rest = word.lower(), after
    witnesses, claim = split_refs(rest)
    return assess.issue(
        ws, home, unquote(target), unquote(kind), grade, unquote(claim), assess.refs(witnesses)
    )


targets_of = assess.targets


def is_refs(word):
    parts = assess.refs(word)
    return bool(parts) and all(
        (part[0] in "ogal" and part[1:].isdigit()) or part.isdigit() for part in parts
    )


def split_refs(text):
    """Retire les références mêlées au texte et rend le texte restant."""
    refs, words = [], []
    for word in text.split():
        if is_refs(word):
            refs.extend(assess.refs(word))
        else:
            words.append(word)
    return ",".join(refs), " ".join(words).strip()


def options(tail):
    """Sépare l’argument courant des options --witness et --option."""
    text, witness, parents = tail, "", ""
    if " --option " in text:
        text, _, parents = text.partition(" --option ")
    if " --witness " in text:
        text, _, witness = text.partition(" --witness ")
    return text.strip(), unquote(witness.strip()), unquote(parents.strip())


def show(a, data):
    scope = data["scope"]
    a.ui.heading("Campagne")
    a.ui.info(
        "Périmètre · "
        + (", ".join(scope["allow"]) or "projet entier")
        + (" · exclus " + ", ".join(scope["deny"]) if scope["deny"] else "")
        + (" · scellée " + data["sealed"] if data["sealed"] else "")
    )
    for aim in data["aims"]:
        proved = ", ".join(f"g{n}" for n in aim["proved_by"]) or "non étayé"
        a.ui.info(f"{aim['id']} · {aim['text']} · {proved}")
    for item in data["observations"]:
        a.ui.info(
            f"{item['id']} · {item['target']} · {item['outcome']} · {item['scope']} · {item['detail']}"
        )
        if item["warning"]:
            a.ui.warn(item["id"] + " · " + item["warning"])
    for item in data["leads"]:
        a.ui.info(f"{item['id']} · {item['state']} · {item['hypothesis']} · {' '.join(item['parents'])}")
    for item in data["issues"]:
        witness = ", ".join(item["witness"])
        a.ui.info(
            f"{item['id']} · {item['state']} · {item['grade']} · {item['target']} · {item['kind']} · "
            f"{item['claim']} · {witness}"
        )
        for line in item["notes"]:
            a.ui.warn(item["id"] + " · " + line)
    text = json.dumps(data, ensure_ascii=False)
    return clip(text, 16000)
