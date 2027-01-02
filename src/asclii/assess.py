"""Campagne d'évaluation adverse locale : périmètre, constats, griefs vérifiables.

La campagne tient un registre unique par projet. Le périmètre est déclaré avant
toute conclusion : ce qui tombe hors périmètre reste un renseignement. Un grief
n'existe que rattaché à des constats du périmètre, et son niveau déclaré est
ramené à « indice » tant qu'aucun témoin reproductible ne l'étaye. La revérification
relit les seuls témoins locaux, sans l'énoncé du grief ; un grief retiré entraîne
les pistes et les objectifs qu'il étayait.
"""

from __future__ import annotations

import re

from .common import Problem, atomic_write, clip, fingerprint, json_string, load_json, timestamp, unquote
from .cyber import digest

ACTIONS = (
    "open",
    "scope",
    "aim",
    "note",
    "lead",
    "issue",
    "retest",
    "retract",
    "attest",
    "seal",
    "status",
    "export",
)
# Anciennes écritures et formes courtes, ramenées à l’action canonique.
ALIASES = {
    "allow": "scope",
    "deny": "scope",
    "obs": "note",
    "find": "issue",
    "verify": "retest",
    "withdraw": "retract",
    "close": "attest",
}
# Ce que fait chaque verbe, dans l’ordre d’usage : rappelé après chaque commande de
# campagne et affiché par /help assess.
GUIDE = (
    ("[objectif] | cible · !exclu", "cadrer la campagne : objectif à prouver et périmètre autorisé"),
    ("aim objectif", "ajouter un objectif à prouver"),
    ("scope cible · !motif", "corriger le périmètre · ! exclut une cible"),
    ("note cible ok|non|erreur constat", "consigner un fait vu · --witness fichier en fait une preuve"),
    ("lead hypothèse o1,g1", "ouvrir une piste à tester, appuyée sur des constats"),
    ("issue cible nature o1 énoncé", "déposer un grief · niveau indice ou prouve, déduit du témoin"),
    ("retest g1", "revérifier un grief par son seul témoin · un échec le retire"),
    ("retract g1 motif", "retirer un grief à la main"),
    ("attest [a1 g1]", "conclure : les griefs confirmés étayent l’objectif"),
    ("seal", "sceller la campagne · plus aucune modification"),
    ("export rapport.json", "écrire le dossier complet en JSON"),
)
OUTCOMES = ("ok", "negative", "error")
# Formes tapées à la main, ramenées aux trois résultats canoniques.
OUTCOME_ALIASES = {
    "ok": "ok",
    "ko": "negative",
    "non": "negative",
    "negative": "negative",
    "err": "error",
    "error": "error",
    "erreur": "error",
}
GRADES = ("indice", "prouve")
RANKS = {"indice": 1, "prouve": 2}
TOOLS = (
    "set_aim",
    "allow_target",
    "note_observation",
    "open_lead",
    "file_issue",
    "retest_issue",
    "attest_aim",
    "campaign_state",
)
# Actions ouvertes à une analyse déléguée en lecture seule : elle consigne ses
# constats et ses pistes, sans déclarer le périmètre ni conclure.
REPORT = ("note_observation", "open_lead", "campaign_state")


def folder(ws, home):
    return home / "assess" / fingerprint(str(ws.root).encode())


def path(ws, home):
    return folder(ws, home) / "campaign.json"


def blank(ws):
    return {
        "root": str(ws.root),
        "started": timestamp(),
        "sealed": "",
        "scope": {"allow": [], "deny": [], "intel": []},
        "aims": [],
        "leads": [],
        "observations": [],
        "issues": [],
    }


def _current(ws, home):
    """Registre du projet, ouvert dès la première déclaration de cadre."""
    campaign = load_json(path(ws, home), None)
    if not campaign or campaign.get("root") != str(ws.root):
        return blank(ws)
    return campaign


def start(ws, home, goal="", targets=()):
    """Ouvre la campagne ou la reprend : rappeler open n’efface rien."""
    campaign = _current(ws, home)
    frozen(campaign)
    goal = clip(goal.strip(), 600)
    if goal and not any(item["text"].casefold() == goal.casefold() for item in campaign["aims"]):
        campaign["aims"].append(_aim(campaign, goal))
    for target in targets:
        _scope(campaign, target)
    save(ws, home, campaign)
    return campaign


def _scope(campaign, target):
    """Une cible entre dans le périmètre, un motif préfixé « ! » en sort."""
    target = target.strip().strip("/")
    deny = target.startswith("!")
    target = target.lstrip("!").strip().strip("/")
    if not target:
        return campaign["scope"]
    scope = campaign["scope"]
    if deny:
        if target not in scope["deny"]:
            scope["deny"].append(target)
        return scope
    if target not in scope["allow"]:
        scope["allow"].append(target)
    if target in scope["intel"]:
        scope["intel"].remove(target)
    return scope


def load(ws, home):
    campaign = load_json(path(ws, home), None)
    if not campaign or campaign.get("root") != str(ws.root):
        raise Problem("Aucune campagne. Ouvre-la avec /assess open suivi de l’objectif.")
    return campaign


def save(ws, home, campaign):
    atomic_write(path(ws, home), (json_string(campaign) + "\n").encode())


def frozen(campaign):
    if campaign["sealed"]:
        raise Problem(
            "Campagne scellée · les constats sont figés. Seuls les griefs et leur revérification restent ouverts."
        )


def settled(campaign):
    aims = campaign["aims"]
    return bool(aims) and all(item["proved_by"] for item in aims)


def _aim(campaign, text):
    return {
        "id": len(campaign["aims"]) + 1,
        "text": clip(text.strip(), 600),
        "proved_by": [],
        "stamp": timestamp(),
    }


def hits(rule, target):
    rule = rule.strip().strip("/")
    if rule in ("*", "."):
        return True
    return target == rule or target.startswith((rule + "/", rule + ":")) or target.endswith("." + rule)


def covered(campaign, target):
    target = target.strip().strip("/")
    if not target:
        return False
    scope = campaign["scope"]
    if any(hits(rule, target) for rule in scope["deny"]):
        return False
    return any(hits(rule, target) for rule in (scope["allow"] or ["."]))


def _item(items, number, label):
    for item in items:
        if item["id"] == number:
            return item
    raise Problem(f"{label} {number} absent de la campagne.")


def parse(ref, default=""):
    ref = str(ref).strip().lower()
    if not ref:
        raise Problem("Référence vide.")
    kind, number = (ref[0], ref[1:]) if ref[0].isalpha() else (default, ref)
    if kind not in ("o", "g", "a", "l") or not number.isdigit():
        raise Problem("Référence attendue · o3 pour un constat, g2 pour un grief, a1 pour un objectif.")
    return kind, int(number)


def node(campaign, ref, default=""):
    kind, number = parse(ref, default)
    table, label = {
        "o": ("observations", "Constat"),
        "g": ("issues", "Grief"),
        "a": ("aims", "Objectif"),
        "l": ("leads", "Piste"),
    }[kind]
    return kind, number, _item(campaign[table], number, label)


def aim_of(campaign, ref):
    text = str(ref).strip()
    if (text[:1].lower() == "a" and text[1:].isdigit()) or text.isdigit():
        return node(campaign, text, "a")[2]
    for item in campaign["aims"]:
        if item["text"].casefold() == text.casefold():
            return item
    raise Problem(
        "Objectif inconnu · "
        + (" · ".join(f"a{item['id']} {item['text']}" for item in campaign["aims"]) or "aucun")
    )


def set_aim(ws, home, text):
    campaign = _current(ws, home)
    frozen(campaign)
    text = clip(text.strip(), 600)
    if not text:
        raise Problem("Objectif nécessaire.")
    if any(item["text"].casefold() == text.casefold() for item in campaign["aims"]):
        raise Problem("Cet objectif est déjà suivi.")
    record = _aim(campaign, text)
    campaign["aims"].append(record)
    save(ws, home, campaign)
    return record


def allow_target(ws, home, target):
    campaign = _current(ws, home)
    frozen(campaign)
    target = target.strip().lstrip("!").strip().strip("/")
    if not target:
        raise Problem("Cible ou motif nécessaire.")
    _scope(campaign, target)
    save(ws, home, campaign)
    return {"allow": campaign["scope"]["allow"]}


def deny_target(ws, home, pattern):
    campaign = _current(ws, home)
    frozen(campaign)
    pattern = pattern.strip().lstrip("!").strip().strip("/")
    if not pattern:
        raise Problem("Motif à exclure nécessaire.")
    _scope(campaign, "!" + pattern)
    save(ws, home, campaign)
    return {"deny": campaign["scope"]["deny"]}


def note(ws, home, target, outcome, detail, *, witness="", actor="", method=""):
    campaign = load(ws, home)
    frozen(campaign)
    outcome = OUTCOME_ALIASES.get(outcome.strip().lower(), outcome.strip().lower())
    if outcome not in OUTCOMES:
        raise Problem("Résultat attendu · ok, ko ou err.")
    target, detail = target.strip(), clip(detail.strip(), 2000)
    if not target or not detail:
        raise Problem("Cible et constat nécessaires.")
    mark = {"path": "", "sha256": ""}
    if witness:
        file = ws.path(witness)
        if not file.is_file():
            raise Problem("Témoin introuvable · " + witness)
        mark = {"path": ws.rel(file), "sha256": digest(file)}
    inside = covered(campaign, target)
    record = {
        "id": len(campaign["observations"]) + 1,
        "target": target,
        "outcome": outcome,
        "detail": detail,
        "actor": actor.strip(),
        "method": method.strip(),
        "witness": mark,
        "scope": "allow" if inside else "intel",
        "warning": "",
        "stamp": timestamp(),
    }
    if not inside:
        if target not in campaign["scope"]["intel"]:
            campaign["scope"]["intel"].append(target)
        record["warning"] = "Hors périmètre · renseignement conservé, jamais un grief."
    elif outcome == "negative" and not (record["actor"] or record["method"]):
        record["warning"] = (
            "Constat négatif sans acteur ni méthode · ne l’étends pas au-delà du cas observé."
        )
    campaign["observations"].append(record)
    save(ws, home, campaign)
    return record


def lead(ws, home, hypothesis, parents=()):
    campaign = load(ws, home)
    frozen(campaign)
    text = clip(hypothesis.strip(), 1000)
    if not text:
        raise Problem("Hypothèse nécessaire.")
    anchors = []
    for parent in parents:
        kind, number, item = node(campaign, parent, "o")
        if kind == "g" and item["state"] == "retracted":
            raise Problem(
                f"Le grief g{number} a été retiré · appuie la piste sur un constat qui tient toujours."
            )
        anchors.append(f"{kind}{number}")
    record = {
        "id": len(campaign["leads"]) + 1,
        "hypothesis": text,
        "parents": anchors,
        "state": "open",
        "stamp": timestamp(),
    }
    campaign["leads"].append(record)
    save(ws, home, campaign)
    return record


def mark_of(target, kind, claim):
    text = "|".join((target.casefold(), kind.casefold(), re.sub(r"\W+", " ", claim.casefold()).strip()))
    return fingerprint(text.encode())


def issue(ws, home, target, kind, grade, claim, witnesses=()):
    campaign = load(ws, home)
    target, kind, claim = target.strip(), kind.strip() or "constat", clip(claim.strip(), 2000)
    if not target or not claim:
        raise Problem("Cible et énoncé nécessaires.")
    declared = grade.strip().lower()
    if declared and declared not in GRADES:
        raise Problem("Niveau attendu · " + ", ".join(GRADES) + ", ou vide pour le déduire.")
    if not covered(campaign, target):
        raise Problem(
            f"Hors périmètre · {target} reste un renseignement. Déclare la cible avec "
            "/assess scope ou « /assess objectif | cible » avant de consigner un grief."
        )
    if not witnesses:
        raise Problem("Aucun grief sans constat. Enregistre d’abord une observation.")
    chosen = []
    for ref in witnesses:
        number = node(campaign, ref, "o")[1]
        observation = _item(campaign["observations"], number, "Constat")
        if observation["scope"] != "allow":
            raise Problem(f"Le constat o{number} est hors périmètre · il n’étaye pas un grief.")
        if observation["outcome"] != "ok":
            raise Problem(f"Le constat o{number} est « {observation['outcome']} » · il ne prouve rien.")
        if observation not in chosen:
            chosen.append(observation)
    repro = any(item["witness"]["sha256"] for item in chosen)
    # Sans niveau déclaré, seuls les constats porteurs d’un témoin donnent un grief prouvé.
    grade = declared or ("prouve" if repro else "indice")
    notes = []
    if grade == "prouve" and not repro:
        grade = "indice"
        notes.append("Niveau déclaré non étayé par un témoin reproductible · grief ramené à indice.")
    mark = mark_of(target, kind, claim)
    for current in campaign["issues"]:
        if current["mark"] != mark:
            continue
        added = [item["id"] for item in chosen if item["id"] not in current["witness"]]
        current["witness"] = sorted({*current["witness"], *(item["id"] for item in chosen)})
        better = []
        if RANKS[grade] > RANKS[current["grade"]]:
            current["grade"] = grade
            better.append("niveau " + grade)
        if repro and not current["repro"]:
            current["repro"] = True
            better.append("témoin reproductible")
        if current["state"] == "retracted" and not better:
            current["notes"].append("Grief retiré · constats rattachés sans effet.")
        elif current["state"] == "retracted":
            current["state"] = "open"
            current["notes"].append("Grief rouvert par un constat plus solide.")
        save(ws, home, campaign)
        return {
            "duplicate": current["id"],
            "bound": added,
            "improved": better,
            "state": current["state"],
        }
    record = {
        "id": len(campaign["issues"]) + 1,
        "target": target,
        "kind": kind,
        "grade": grade,
        "declared": declared,
        "claim": claim,
        "witness": [item["id"] for item in chosen],
        "mark": mark,
        "repro": repro,
        "state": "open",
        "notes": notes,
        "retested": "",
        "stamp": timestamp(),
    }
    campaign["issues"].append(record)
    save(ws, home, campaign)
    return record


def retract(ws, home, ref, reason=""):
    campaign = load(ws, home)
    _, number, record = node(campaign, ref, "g")
    record["state"] = "retracted"
    record["notes"].append(clip(reason or "Grief retiré.", 400))
    for item in campaign["leads"]:
        if f"g{number}" in item["parents"]:
            item["state"] = "dropped"
    dropped = [item["id"] for item in campaign["leads"] if item["state"] == "dropped"]
    unproven = []
    for aim in campaign["aims"]:
        if number in aim["proved_by"]:
            aim["proved_by"] = [n for n in aim["proved_by"] if n != number]
            unproven.append(aim["id"])
    save(ws, home, campaign)
    return {"retracted": number, "leads": dropped, "unproven": unproven}


def retest(ws, home, ref):
    campaign = load(ws, home)
    _, number, record = node(campaign, ref, "g")
    if record["state"] == "retracted":
        raise Problem(f"Le grief g{number} est déjà retiré.")
    held, missed = [], []
    for observation_id in record["witness"]:
        mark = _item(campaign["observations"], observation_id, "Constat")["witness"]
        if not mark.get("sha256"):
            continue
        file = ws.path(mark["path"])
        if file.is_file() and digest(file) == mark["sha256"]:
            held.append(observation_id)
        else:
            missed.append(observation_id)
    if missed:
        saved = retract(ws, home, ref, "Témoin modifié ou disparu · grief retiré.")
        return {"held": held, "missed": missed, **saved}
    if not held:
        record["notes"].append(
            "Aucun témoin reproductible · le grief reste une piste, pas un grief confirmé."
        )
        record["state"] = "open"
    else:
        record["state"] = "confirmed"
        record["retested"] = timestamp()
    save(ws, home, campaign)
    return {"issue": number, "state": record["state"], "held": held, "missed": []}


def attest(ws, home, aim_ref="", refs=()):
    """Sans argument, l’objectif cité ou le premier est étayé par tous les griefs confirmés."""
    campaign = load(ws, home)
    if not campaign["aims"]:
        raise Problem("Aucun objectif déclaré · /assess objectif | cibles")
    aim = aim_of(campaign, aim_ref or "a1")
    if not refs:
        refs = [f"g{item['id']}" for item in campaign["issues"] if item["state"] == "confirmed"]
        if not refs:
            raise Problem("Un objectif n’est étayé que par des griefs confirmés. Lance retest.")
    for ref in refs:
        _, number, record = node(campaign, ref, "g")
        if record["state"] == "retracted":
            raise Problem(f"Le grief g{number} est retiré · il n’étaye aucun objectif.")
        if record["state"] != "confirmed":
            raise Problem(f"Le grief g{number} n’est pas revérifié · lance retest avant de conclure.")
        if number not in aim["proved_by"]:
            aim["proved_by"].append(number)
    save(ws, home, campaign)
    return {"aim": aim["id"], "proved_by": aim["proved_by"], "settled": settled(campaign)}


def seal(ws, home):
    campaign = load(ws, home)
    if campaign["sealed"]:
        raise Problem("Campagne déjà scellée.")
    campaign["sealed"] = timestamp()
    save(ws, home, campaign)
    return {"sealed": campaign["sealed"]}


def state(campaign):
    return {
        "opened": campaign["started"],
        "sealed": campaign["sealed"],
        "settled": settled(campaign),
        "scope": campaign["scope"],
        "aims": [
            {"id": f"a{item['id']}", "text": item["text"], "proved_by": item["proved_by"]}
            for item in campaign["aims"]
        ],
        "observations": [
            {
                "id": f"o{item['id']}",
                "target": item["target"],
                "outcome": item["outcome"],
                "scope": item["scope"],
                "detail": clip(item["detail"], 240),
                "warning": item["warning"],
                "witness": item["witness"]["path"],
            }
            for item in campaign["observations"]
        ],
        "leads": [
            {
                "id": f"l{item['id']}",
                "hypothesis": item["hypothesis"],
                "parents": item["parents"],
                "state": item["state"],
            }
            for item in campaign["leads"]
        ],
        "issues": [
            {
                "id": f"g{item['id']}",
                "target": item["target"],
                "kind": item["kind"],
                "grade": item["grade"],
                "declared": item["declared"],
                "state": item["state"],
                "claim": clip(item["claim"], 240),
                "witness": [f"o{n}" for n in item["witness"]],
                "notes": item["notes"],
            }
            for item in campaign["issues"]
        ],
    }


def status(ws, home):
    return state(load(ws, home))


def report(ws, home, output=""):
    data = status(ws, home)
    value = json_string(data)
    if output:
        file = ws.path(output)
        if file.suffix.lower() != ".json" or file.exists():
            raise Problem("Choisis un nouveau fichier .json.")
        atomic_write(file, (json_string(data) + "\n").encode(), exclusive=True)
        return f"Rapport · {ws.rel(file)}\n{value}"
    return value


def refs(text):
    return [item.strip() for item in str(text).replace(";", ",").split(",") if item.strip()]


def targets(text):
    """Découpe un périmètre écrit à la main : virgules, points médians, points-virgules."""
    cleaned = str(text).replace("·", ",").replace(";", ",").replace("|", ",")
    return [unquote(item.strip()) for item in cleaned.split(",") if item.strip()]


def invoke(ws, home, name, args):
    """Point d’entrée des outils du modèle : une action de campagne par outil."""
    if name == "campaign_state":
        return status(ws, home)
    if name == "set_aim":
        return set_aim(ws, home, args["text"])
    if name == "allow_target":
        return allow_target(ws, home, args["target"])
    if name == "note_observation":
        return note(
            ws,
            home,
            args["target"],
            args["outcome"],
            args["detail"],
            witness=args.get("witness", ""),
            actor=args.get("actor", ""),
            method=args.get("method", ""),
        )
    if name == "open_lead":
        return lead(ws, home, args["hypothesis"], refs(args.get("parents", "")))
    if name == "file_issue":
        return issue(
            ws,
            home,
            args["target"],
            args["kind"],
            args["grade"],
            args["claim"],
            refs(args.get("witnesses", "")),
        )
    if name == "retest_issue":
        return retest(ws, home, args["issue"])
    if name == "attest_aim":
        return attest(ws, home, args["aim"], refs(args.get("issues", "")))
    raise Problem("Outil de campagne inconnu.")
