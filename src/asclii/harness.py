"""Observations du tour, contrôles locaux et bilan du journal d’outils."""

from __future__ import annotations

import json
import re
from collections import Counter

from .common import Problem, clip, fingerprint, redact, timestamp


def verify(ws, path, check, expected):
    target = ws.path(path)
    if check in ("exists", "missing"):
        ok = target.exists() == (check == "exists")
    elif check in ("contains", "absent", "equals", "json", "sha256"):
        if check in ("contains", "absent") and not expected:
            raise Problem("Texte à vérifier manquant.")
        if check == "sha256":
            from .cyber import digest

            ok = digest(target) == expected.lower()
        else:
            text = ws.read(path)
            if check == "json":
                json.loads(text)
                ok = True
            elif check == "equals":
                ok = text == expected
            else:
                ok = (expected in text) == (check == "contains")
    else:
        raise Problem("Contrôle inconnu.")
    if not ok:
        raise Problem(f"Contrôle négatif · {ws.rel(target)} · {check}")
    return f"Vérifié · {ws.rel(target)} · {check}"


def record(p, call, result, elapsed):
    """Ne pas recopier URL, commandes, données saisies ou sortie des outils dans la trace."""
    try:
        args = json.loads(call["arguments"])
    except (ValueError, TypeError):
        args = {}
    if not isinstance(args, dict):
        args = {}
    name = call["name"]
    action = name
    if name in ("browser", "cyber", "verify_file"):
        variant = args.get("action" if name != "verify_file" else "check", "")
        if isinstance(variant, str) and re.fullmatch("[a-z0-9_]{1,24}", variant):
            action += "." + variant
    status = "exécuté"
    if result.startswith(("Erreur ·", "Erreur MCP", "HTTP 4", "HTTP 5")):
        status = "échec"
    elif result.startswith(("Non exécuté", "Action non exécutée")):
        status = "ignoré"
    elif result.startswith("Résultat incertain"):
        status = "incertain"
    elif name in ("run_shell", "run_plugin", "process_output", "start_process"):
        code = re.match(r"PID \d+ · code (-?\d+)", result)
        status = ("exécuté" if code[1] == "0" else "échec") if code else "en cours"
    elif name == "verify_file" or action == "browser.expect":
        status = "vérifié"
    entry = {
        "step": p["count"],
        "action": redact(clip(action, 64)),
        "status": status,
        "ms": round(elapsed * 1000),
        "at": timestamp(),
    }
    if name in (
        "verify_file",
        "read_file",
        "write_file",
        "edit_file",
        "move_file",
        "delete_file",
    ) and isinstance(args.get("path"), str):
        path = args.get("destination") if name == "move_file" else args["path"]
        if isinstance(path, str):
            entry["file"] = redact(clip(path, 200))
    if name == "browser" and (match := re.search(r"\b(t[0-9a-f]{6}) · .*? · fenêtre ", result)):
        entry["tab"] = match[1]
    if status == "échec":
        entry["error_id"] = fingerprint(result.encode())[:10]
    trace = p.setdefault("trace", [])
    trace.append(entry)
    return status


def summary(p):
    events = p.get("trace", [])
    counts = Counter(e["status"] for e in events)
    checks = [e for e in events if e["status"] == "vérifié"]
    failures = [e for e in events if e["status"] in ("échec", "incertain")]
    unchecked = set()
    for entry in events:
        if path := entry.get("file"):
            if (
                entry["action"] in ("write_file", "edit_file", "delete_file", "move_file")
                and entry["status"] == "exécuté"
            ):
                unchecked.add(path)
            if entry["status"] == "vérifié":
                unchecked.discard(path)
    return {
        "unchecked_files": sorted(unchecked),
        "actions": len(events),
        "outcomes": dict(counts),
        "checks": checks[-10:],
        "recent_errors": failures[-5:],
        "recent": events[-10:],
    }


def scenario(app, path):
    """Valider le scénario avant la première étape et utiliser les mêmes outils que l'agent."""
    from time import monotonic

    from . import browser, cyber

    app.idle()
    steps = json.loads(app.ws.read(path))
    if not isinstance(steps, list) or not steps:
        raise Problem("Scénario attendu · liste JSON non vide.")
    box = app.toolbox("code")
    prepared = []
    aliases = set()
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict) or step.get("tool") not in ("browser", "verify_file", "cyber"):
            raise Problem(f"Étape {i} · outil inconnu.")
        args = step.copy()
        name = args.pop("tool")
        alias = args.pop("as", None)
        conditions = args.pop("assert", None)
        if conditions is not None and (
            name != "cyber" or not isinstance(conditions, dict) or not conditions
        ):
            raise Problem(f"Étape {i} · assert attend les valeurs JSON du rapport.")
        if alias is not None and (
            name != "browser"
            or not isinstance(alias, str)
            or not re.fullmatch(r"[a-z][a-z0-9_-]*", alias)
            or alias in aliases
        ):
            raise Problem(f"Étape {i} · alias d’onglet invalide ou dupliqué.")
        if name == "browser":
            if args.get("action") not in browser.ACTIONS:
                raise Problem(f"Étape {i} · action navigateur inconnue.")
            for key in ("tab", "value", "target"):
                args.setdefault(key, "")
            if args["tab"] and (not isinstance(args["tab"], str) or args["tab"] not in aliases):
                raise Problem(f"Étape {i} · alias d’onglet absent.")
        elif name == "cyber":
            if args.get("action") not in cyber.ACTIONS:
                raise Problem(f"Étape {i} · analyse inconnue.")
            args.setdefault("target", ".")
            args.setdefault("option", "")
            args.setdefault("output", "")
        else:
            args.setdefault("expected", "")
            if args.get("check") not in (
                "exists",
                "missing",
                "contains",
                "absent",
                "equals",
                "json",
                "sha256",
            ):
                raise Problem(f"Étape {i} · contrôle inconnu.")
        args = box.validate(name, args)
        if alias:
            aliases.add(alias)
        prepared.append((name, args, alias, conditions))

    run = {"model": "Scénario local", "trace": []}
    app.last_run = run
    tabs = {}
    for i, (name, args, alias, conditions) in enumerate(prepared, 1):
        if args.get("tab"):
            args["tab"] = tabs[args["tab"]]
        run["count"] = i
        call = {"name": name, "arguments": json.dumps(args)}
        started = monotonic()
        try:
            result = box.invoke(name, args, None)
            if conditions:
                data = json.loads(app.ws.read(args["output"]) if args["output"] else result)
                for key, expected in conditions.items():
                    if key not in data or data[key] != expected or type(data[key]) is not type(expected):
                        raise Problem("Contrôle négatif · " + key)
        except (Problem, ValueError, OSError) as exc:
            record(run, call, "Erreur · " + str(exc), monotonic() - started)
            raise Problem(f"Étape {i}/{len(steps)} · {name} · {exc}") from exc
        status = record(run, call, result, monotonic() - started)
        if conditions:
            status = run["trace"][-1]["status"] = "vérifié"
        app.ui.info(f"{i}/{len(steps)} · {run['trace'][-1]['action']} · {status}")
        if status == "échec":
            raise Problem(f"Arrêt à l’étape {i} · {clip(result, 240)}")
        if alias:
            tabs[alias] = app.browser.current
        if name == "cyber" and not args.get("output"):
            app.ui.info(clip(result, 2000))
    app.ui.ok(f"Scénario terminé · {len(steps)} étapes")
    return run
