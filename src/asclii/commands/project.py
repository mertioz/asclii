from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from ..common import Problem, atomic_write, clip, identifier, new_child_env, redact, split_first, unquote
from ..context import attach
from . import command
from .verbs import DETAILS

GROUP = "Projet"


@command("pwd", GROUP, "Afficher le dossier actif", "")
def pwd(a, arg, key):
    a.ui.info(a.s.cwd)


@command(
    "cd",
    GROUP,
    "Ouvrir un autre dossier ou y déplacer la discussion",
    "move",
    "chemin",
    detail=DETAILS["cd"],
)
def cd(a, arg, key):
    a.idle()
    if not arg:
        return pwd(a, arg, key)
    new_root = (a.ws.root / Path(os.path.expandvars(unquote(arg))).expanduser()).resolve(strict=True)
    if not new_root.is_dir():
        raise Problem("Ce chemin ne mène pas à un dossier.")
    if new_root == a.ws.root:
        return pwd(a, arg, key)
    if key == "move":
        if a.s.turns and not a.approve(
            "Continuer la conversation dans ce dossier ? L’historique des éditions reste lié à l’original."
        ):
            return
        target = a.s.fork()
        target.cwd = str(new_root)
        target.name = a.s.name
        a.store.save(target)
    else:
        target = a.new(new_root)
    a.switch_session(target)
    a.ui.ok(f"{a.s.cwd} · {a.s.short}")


@command("init", GROUP, "Créer un fichier AGENTS.md adapté au projet")
def init(a, arg, key):
    target = a.ws.path("AGENTS.md")
    if target.exists():
        a.ui.info("AGENTS.md existe déjà. /read AGENTS.md pour le consulter.")
        return
    if a.permission == "read":
        raise Problem("Création désactivée en lecture seule.")
    files = list(a.ws.files(limit=1000))
    headings = sorted({f.split("/")[0] for f in files if "/" in f and not f.startswith(".")})[:16]
    checks = []
    if "package.json" in files:
        import json

        scripts = json.loads(a.ws.read("package.json")).get("scripts", {})
        pm = next(
            (
                v
                for k, v in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"))
                if k in files
            ),
            "npm",
        )
        for task in ("test", "lint", "build", "typecheck"):
            if task in scripts:
                checks.append(f"{pm} run {task}")
    if (
        "pytest.ini" in files
        or "pyproject.toml" in files
        and "pytest" in a.ws.read("pyproject.toml")
        or any(p.startswith("tests/test_") and p.endswith(".py") for p in files)
    ):
        checks.append("python -m pytest")
    if "Cargo.toml" in files:
        checks.append("cargo test")
    if "go.mod" in files:
        checks.append("go test ./...")
    content = f"# {a.ws.root.name}\n\n## Repères\n\n"
    content += (
        "Dossiers principaux · " + ", ".join(headings) + "\n"
        if headings
        else "Décris ici les points d’entrée du projet.\n"
    )
    content += "\n## Méthode\n\n- Lire les fichiers concernés avant modification.\n- Respecter les conventions en place et préserver les changements de l’utilisateur.\n- Éviter les secrets, les fichiers générés et les dépendances tierces.\n"
    content += "\n## Vérifications à adapter\n\n"
    content += (
        "\n".join("- " + c for c in checks) or "- Indiquer ici la commande de vérification du projet."
    )
    content += "\n"
    atomic_write(target, content.encode(), exclusive=True)
    a.ui.ok("AGENTS.md créé. Il sera relu au prochain tour.")


@command(
    "mention", GROUP, "Joindre un fichier au prochain message", "", "[chemin]", detail=DETAILS["mention"]
)
def mention(a, arg, key):
    if not arg:
        arg = a.ui.pick("Ajouter un fichier", [(p, "") for p in a.ws.files(limit=2500)])
        if not arg:
            return
    item = attach(a.ws, arg, a.client.key)
    if any(current["name"] == item["name"] for current in a.attachments):
        a.ui.info("Fichier déjà joint.")
        return
    a.attachments.append(item)
    a.ui.ok(f"{item['name']} · sera envoyé au prochain message. /drop pour retirer.")


@command(
    "ide",
    GROUP,
    "Joindre un fichier ou la sélection de l’éditeur externe",
    "",
    "[chemin]",
    detail=DETAILS["ide"],
)
def ide(a, arg, key):
    if arg:
        return mention(a, arg, key)
    return editor(a, "selection", "ide")


@command(
    "drop", GROUP, "Retirer une ou toutes les pièces jointes", "", "[chemin | all]", detail=DETAILS["drop"]
)
def drop(a, arg, key):
    if not arg or arg == "all":
        a.attachments.clear()
    else:
        rel = a.ws.rel(a.ws.path(arg))
        a.attachments = [p for p in a.attachments if p["name"] != rel]
    a.ui.info(f"{len(a.attachments)} pièce(s) restante(s).")


@command(
    "context",
    GROUP,
    "Estimer localement le prochain contexte et voir sa répartition",
    "",
    "[demande à simuler]",
    detail=DETAILS["context"],
)
def context(a, arg, key):
    from ..common import json_string
    from ..context import expand_mentions
    from ..efficiency import approximate_tokens, history_window, policy, text_bytes_of
    from ..engine import Engine
    from ..models import model_info

    s = a.s
    opts = policy(a.cfg, s.model)
    history = history_window(s, opts.history)
    rows = [
        ("Profil", "éco" if opts.economy else "équilibré"),
        ("Historique", f"{history.size} / {opts.history} caractères"),
        ("Tours condensés localement", history.condensed),
        ("AGENTS.md", "présent" if (a.ws.root / "AGENTS.md").exists() else "absent"),
        ("Mémoire", "activée" if a.cfg.memory else "désactivée"),
    ]
    pending = s.pending
    data = pending
    if not data and model_info(s.model)["api"] in ("responses", "chat_completions"):
        parts = expand_mentions(a.ws, arg, a.attachments, a.client.key)
        engine = Engine(a.store, a.client, a.ui, a.toolbox(), a.ext)
        data = engine.prepare(s, arg, attachments=parts)
    if data:
        prior = data.get("replay", []) + data.get("items", [])
        dev = data.get("instructions", "")
        remainder = []
        for item in prior:
            if item.get("role") in ("developer", "system") and isinstance(item.get("content"), str):
                dev += item["content"]
            else:
                remainder.append(item)
        instructions = approximate_tokens(dev)
        specs = approximate_tokens(json_string(data["tools"])) if data.get("tools") else 0
        messages = round(text_bytes_of(remainder) / 3.2)
        approximate = instructions + specs + messages
        rows.extend(
            [
                ("Consignes", f"≈ {instructions} tokens"),
                (f"Outils locaux · {len(data['tools'])}", f"≈ {specs} tokens"),
                ("Messages, fichiers texte et résultats", f"≈ {messages} tokens"),
                ("Total texte indicatif", f"≈ {approximate} tokens"),
                (
                    "Effort",
                    "Continu · 24 h"
                    if data.get("continu")
                    else "Persistent"
                    if data["options"].get("persistent")
                    else data["options"].get("effort", "auto"),
                ),
                ("Condensation distante", str(data["options"].get("compaction", "—"))),
            ]
        )
        if data.get("light"):
            rows[1:5] = [("Requête", "isolée sans outils ni historique")]
        if data.get("short_files"):
            rows.append(("Grandes pièces jointes par extraits", data["short_files"]))
        if data.get("attachments"):
            rows.append(("Pièces jointes", ", ".join(data["attachments"])))
        elif not pending:
            rows.extend((part.get("name", "pièce"), part["type"]) for part in parts)
        if pending:
            rows.append(("État du tour", pending.get("stage")))
        if s.last_usage:
            rows.append(("Dernière entrée mesurée", s.last_usage["input"]))
    else:
        rows.extend((item.get("name", "pièce"), item["type"]) for item in a.attachments)
    a.ui.table(("Contexte", "Taille ou état"), rows, kind="context")
    a.ui.info(
        "Estimation locale, sans appel API. Hors médias, état chiffré et formatage interne. /usage affiche les compteurs reçus."
    )


@command("files", GROUP, "Parcourir les fichiers du projet", "", "[motif]", detail=DETAILS["files"])
def files(a, arg, key):
    found = list(a.ws.files(pattern=arg or "*", limit=500))
    a.ui.info("\n".join(found) or "Aucun fichier.")


@command("read", GROUP, "Afficher un fichier texte numéroté", "", "chemin", detail=DETAILS["read"])
def read(a, arg, key):
    if not arg:
        raise Problem("Utilise /read chemin.")
    a.ui.info(a.ws.read_lines(arg, count=450))


@command("search", GROUP, "Chercher du texte dans le projet", "", "texte", detail=DETAILS["search"])
def search(a, arg, key):
    a.ui.info(a.ws.search(unquote(arg)))


@command(
    "editor", GROUP, "Composer un message dans l’éditeur externe", "", "[ébauche]", detail=DETAILS["editor"]
)
def editor(a, arg, key):
    if not a.ui.interactive:
        raise Problem("L’éditeur nécessite un terminal interactif.")
    program = os.getenv("VISUAL") or os.getenv("EDITOR") or ("notepad.exe" if os.name == "nt" else "vi")
    from ..extensions import parse_mcp

    cmd = [program] if Path(program).is_file() else parse_mcp(program)["argv"]
    if Path(cmd[0]).stem.lower() in ("code", "code-insiders", "cursor", "codium") and "--wait" not in cmd:
        cmd.append("--wait")
    with tempfile.TemporaryDirectory(prefix="asclii-editor-", dir=a.store.home) as directory:
        path = Path(directory) / "message.md"
        path.write_text("" if key == "ide" else arg, encoding="utf-8")
        res = subprocess.run([*cmd, str(path)], cwd=a.ws.root, env=new_child_env())
        if res.returncode:
            raise Problem("Fermeture de l’éditeur en erreur.")
        text = path.read_text("utf-8-sig").strip()
        if text and key == "ide":
            a.attachments.append(
                {"type": "text", "name": "Sélection IDE", "text": redact(clip(text, 100000), a.client.key)}
            )
            a.ui.ok("Sélection jointe au prochain tour.")
        else:
            a.draft = text


@command(
    "diff",
    GROUP,
    "Afficher les changements Git ou les éditions du dernier tour",
    "",
    "[turn | head | staged | branch base]",
    detail=DETAILS["diff"],
)
def diff(a, arg, key):
    if arg in ("turn", "last"):
        patch = a.ws.patches(a.s.turns[-1].get("changes", [])) if a.s.turns else ""
    else:
        patch = a.ws.diff(arg)
    if patch:
        a.ui.patch(patch)
    else:
        a.ui.info("Aucune différence.")


@command(
    "git",
    GROUP,
    "Voir l’état Git ou les derniers commits",
    "",
    "[status | log | diff]",
    detail=DETAILS["git"],
)
def git(a, arg, key):
    if arg == "log":
        a.ui.info(a.ws.git("log", "-12", "--oneline", "--decorate"))
    elif arg == "diff":
        return diff(a, "", key)
    elif arg in ("", "status"):
        a.ui.info(a.ws.git("status", "--short", "--branch", "--", "."))
    else:
        raise Problem("Utilise /git status, /git log ou /git diff.")


@command(
    "worktree",
    GROUP,
    "Lister, ouvrir ou créer un worktree Git",
    "",
    "[list | add nom | open chemin]",
    detail=DETAILS["worktree"],
)
def worktree(a, arg, key):
    mode, raw = split_first(arg)
    if mode in ("", "list"):
        a.ui.info(a.ws.git("worktree", "list"))
    elif mode == "add":
        a.idle()
        if a.permission == "read":
            raise Problem("Lecture seule.")
        branch = identifier(raw)
        repo = Path(a.ws.git("rev-parse", "--show-toplevel").strip())
        dest = repo.parent / ("asclii-worktrees-" + repo.name) / branch
        if dest.exists():
            raise Problem("Ce worktree existe déjà.")
        if not a.approve(f"Créer une branche {branch} et un worktree dans {dest} ?"):
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        a.ws.git("worktree", "add", "-b", branch, str(dest), "HEAD")
        return cd(a, str(dest), "cd")
    elif mode == "open":
        return cd(a, raw, "cd")
    else:
        raise Problem("Utilise /worktree list, add nom ou open chemin.")


@command("shell", GROUP, "Exécuter une commande shell explicite", "", "commande", detail=DETAILS["shell"])
@command("bg", GROUP, "Lancer une commande shell en arrière-plan", "", "commande", detail=DETAILS["bg"])
def shell(a, arg, key):
    if a.permission == "read" or not arg:
        raise Problem("Commande absente ou lecture seule.")
    if redact(arg, a.client.key) != arg:
        raise Problem("Retire les secrets de la commande.")
    bg = key == "bg"
    if not a.approve("Exécuter avec tes droits ?\n" + arg):
        return
    a.ui.busy("shell")
    try:
        result = a.jobs.start(
            arg,
            a.ws.root,
            86400 if bg else a.cfg.shell_timeout,
            background=bg,
            preview=a.ui.preview if a.ui.interactive else None,
        )
    finally:
        a.ui.stop_busy()
    a.ui.tool_result(result)
    return result


@command(
    "ps", GROUP, "Voir les processus lancés par ASCLII et leur sortie", "", "[pid]", detail=DETAILS["ps"]
)
def ps(a, arg, key):
    jobs = a.jobs.select(arg)
    if not jobs:
        a.ui.info("Aucun terminal en arrière-plan.")
    for job in jobs:
        a.ui.heading(job.command)
        a.ui.tool_result(job.report(15000 if arg else 1000))


@command("stop", GROUP, "Arrêter les terminaux lancés ici", "", "[pid | all]", detail=DETAILS["stop"])
def stop(a, arg, key):
    a.ui.ok(f"{a.jobs.stop(arg)} terminal(aux) retiré(s).")


@command(
    "daemon",
    GROUP,
    "Contrôler les processus d’arrière-plan de cette instance",
    "",
    "[start | stop | status]",
    detail=DETAILS["daemon"],
)
def daemon(a, arg, key):
    if arg == "stop":
        a.jobs.stop()
        a.jobs.enabled = False
    elif arg == "start":
        a.jobs.enabled = True
    elif arg not in ("", "status"):
        raise Problem("Utilise /daemon start, stop ou status.")
    a.ui.info("Exécuteur local " + ("actif" if a.jobs.enabled else "désactivé") + " · lié à ce terminal")
    ps(a, "", key)
