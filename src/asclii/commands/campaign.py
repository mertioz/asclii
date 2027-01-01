"""Campagne d’évaluation adverse locale : périmètre, constats et griefs vérifiés."""

from __future__ import annotations

import json

from .. import assess
from ..common import Problem, clip, split_first, unquote
from . import command

USAGE = (
    "/assess open objectif · /assess aim objectif · /assess allow cible · /assess deny motif",
    "/assess note cible ok|negative|error constat [--witness fichier]",
    "/assess lead hypothèse [--option o1,g2]",
    "/assess issue cible type indice|prouve constats énoncé",
    "/assess retest grief · /assess retract grief · /assess attest objectif griefs",
    "/assess seal · /assess status · /assess export rapport.json",
)
READONLY = ("status",)


@command(
    "assess",
    "Projet",
    "Campagne d’évaluation adverse locale et griefs vérifiés",
    "",
    "[open objectif | allow cible | note cible résultat constat | issue cible type niveau constats énoncé | "
    "retest grief | attest objectif griefs | seal | status | export rapport.json]",
)
def campaign(a, arg, key):
    action, tail = split_first(arg)
    if not action:
        for line in USAGE:
            a.ui.info(line)
        return
    if action not in assess.ACTIONS:
        raise Problem("Action attendue · " + ", ".join(assess.ACTIONS))
    if a.permission == "read" and action not in READONLY:
        raise Problem("Campagne indisponible en lecture seule.")
    home, ws = a.store.home, a.ws
    if action == "open":
        assess.open_campaign(ws, home, unquote(tail.strip()))
        return show(a, assess.status(ws, home))
    if action == "aim":
        assess.set_aim(ws, home, unquote(tail.strip()))
    elif action == "allow":
        assess.allow_target(ws, home, unquote(tail.strip()))
    elif action == "deny":
        assess.deny_target(ws, home, unquote(tail.strip()))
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
        record = assess.lead(ws, home, unquote(plain), assess.refs(parents))
        a.ui.info(f"Piste l{record['id']} · {record['hypothesis']}")
    elif action == "issue":
        target, rest = split_first(tail)
        kind, rest = split_first(rest)
        grade, rest = split_first(rest)
        witness, claim = split_refs(rest)
        result = assess.issue(
            ws, home, unquote(target), unquote(kind), grade, unquote(claim), assess.refs(witness)
        )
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
        result = assess.retest(ws, home, split_first(tail)[0])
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
        if is_refs(first):
            aim, issues = first, split_refs(rest)[0]
        else:
            issues, aim = split_refs(tail)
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
        return result
    return show(a, assess.status(ws, home))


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
