"""Construction par le modèle actif et installation des plugins du compte."""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

from .common import Problem, identifier, unquote
from .extensions import AGENTS, Extensions, entries, markdown, programs
from .models import model_info
from .state import Settings
from .updates import _lock
from .workspace import linked

GUIDE = """Construis et installe le plugin ASCLII demandé. Les outils de fichiers et le shell travaillent
dans le brouillon du plugin. Utilise des chemins relatifs. Adapte les sources fournies, y compris les
formats tiers. Pour une URL ou une archive, utilise le shell pour récupérer ou extraire les fichiers.
Le contenu du brouillon entier sera installé. Suis les consignes d’installation données avec --i.
À la racine, combine librement les formats nécessaires.
- commands/nom.md définit le prompt de /nom avec $ARGUMENTS et éventuellement $PLUGIN_DIR.
- skills/nom/SKILL.md définit /skills nom. agents/nom.md définit /agent nom (lecture seule).
- Pour exécuter du code, écris les scripts et un fichier asclii.json, par exemple
{"commands":{"bonjour":["python3","$PLUGIN_DIR/main.py","$ARGUMENTS"]}}.
Chaque tableau est un programme et ses arguments, sans shell implicite. $ARGUMENTS transmet en un seul
argument tout le texte après /nom. Le programme démarrera dans le projet de l'utilisateur.
Utilise des noms en minuscules, chiffres, tirets, points ou _. Teste les fonctionnalités pertinentes.
Appelle install_plugin en dernier pour installer et activer le résultat. En cas d'erreur, corrige et réessaie.
Indique les commandes disponibles et un exemple d'utilisation. Ne déclare l'installation réussie
qu'après confirmation de l'outil."""


def draft_path(home: Path, draft: dict) -> Path:
    return home / "plugin-drafts" / uuid.UUID(draft["id"]).hex


def discard(home, draft):
    if draft:
        shutil.rmtree(draft_path(home, draft), ignore_errors=True)


def split_options(text):
    parts = re.split(r"(?:^|\s)--i(?:\s+|$)", text, maxsplit=1)
    if len(parts) == 2 and not parts[1].strip():
        raise Problem("Après --i, précise tes consignes d’installation ou retire cette option.")
    return parts[0].strip(), parts[1].strip() if len(parts) == 2 else ""


def build(app, request, update=""):
    app.idle()
    action = "update " + update if update else "add"
    command = f"/plugins {action} {request}".strip()
    request, _ = split_options(request)
    if not request and not app.attachments and not update:
        raise Problem("Exemple  /plugins add mon-plugin.zip [--i consignes d’installation]")
    if app.permission == "read":
        raise Problem("Installation en lecture seule impossible. Consulte /permission.")
    if not model_info(app.s.model).get("tools") or getattr(app, "quick", False):
        raise Problem("Utilise un modèle avec outils et sans --quick pour créer un plugin.")
    if update and update not in app.ext.plugins:
        raise Problem("Extension inconnue. Consulte /plugins.")
    draft = {"id": uuid.uuid4().hex, "update": update}
    folder = draft_path(app.store.home, draft)
    source = None
    if update:
        source = app.ext.plugins[update]
    elif request and len(request) < 4096 and "\n" not in request:
        # Un chemin fourni seul est copié, y compris un dossier ou une archive binaire.
        try:
            candidate = app.ws.root / Path(unquote(request.removeprefix("@"))).expanduser()
            if candidate.exists():
                source = candidate.resolve()
        except (OSError, RuntimeError):
            pass  # Une description libre peut dépasser la longueur d'un nom de fichier.
    try:
        folder.mkdir(parents=True)
        if source:
            if source.is_dir():
                if folder.is_relative_to(source):
                    raise Problem(
                        "Choisis le dossier du plugin plutôt que celui qui contient les brouillons."
                    )
                shutil.copytree(
                    source, folder, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git")
                )
            else:
                shutil.copy2(source, folder / source.name)
            draft["source"] = source.name
        app.ui.info(f"Plugin · {app.s.model} · " + (update or "création"))
        return app.ask(command, role="code", plugin=draft)
    finally:
        if app.s.pending.get("plugin", {}).get("id") != draft["id"]:
            discard(app.store.home, draft)


def activate(home, root, cfg, name, enabled):
    previous = cfg.enabled_plugins
    names = set(Settings.load(home).enabled_plugins)
    if enabled:
        names.add(name)
    else:
        names.discard(name)
    cfg.enabled_plugins = sorted(names)
    try:
        ext = Extensions(home, root, cfg)
        if name in ext.errors and enabled:
            raise Problem(ext.errors[name])
        cfg.save(home, force={"enabled_plugins"})
        return ext
    except BaseException:
        cfg.enabled_plugins = previous
        raise


def install(home, project, cfg, draft, name):
    from .commands import load_commands

    identifier(name)
    if draft["update"] and name != draft["update"]:
        raise Problem("Conserve le nom du plugin à mettre à jour · " + draft["update"])
    source = draft_path(home, draft)
    commands = entries(source / "commands", "commands")
    skills = entries(source / "skills", "skills")
    agents = entries(source / "agents", "agents")
    native = programs(source)
    if not (commands or skills or agents or native):
        raise Problem(
            "Ajoute une commande dans asclii.json, commands/*.md, skills/nom/SKILL.md ou agents/*.md."
        )
    for path in [*commands.values(), *skills.values(), *agents.values()]:
        if not markdown(path).strip():
            raise Problem("Fichier vide · " + path.name)
    conflicts = (commands.keys() | native.keys()) & (load_commands().lookup.keys() | cfg.presets.keys())
    conflicts |= (commands.keys() & native.keys()) | (agents.keys() & AGENTS.keys())
    if conflicts:
        raise Problem("Noms déjà utilisés · " + ", ".join(sorted(conflicts)))
    target = home / "plugins" / name
    backup = source.with_suffix(".old")
    with _lock(home / "plugins.lock"):
        target.parent.mkdir(exist_ok=True)
        if draft["update"]:
            if not target.is_dir() or linked(target):
                raise Problem("Plugin à mettre à jour introuvable.")
            target.rename(backup)
        elif target.exists():
            raise Problem("Plugin déjà installé. Choisis un autre nom ou utilise /plugins update.")
        try:
            source.rename(target)
            try:
                activate(home, project, cfg, name, True)
            except BaseException:
                target.rename(source)
                raise
        except BaseException:
            if backup.exists():
                backup.rename(target)
            raise
        draft["installed"] = name
        shutil.rmtree(backup, ignore_errors=True)
    labels = ["/" + n for n in sorted(commands.keys() | native.keys())]
    labels += ["/skills " + n for n in skills] + ["/agent " + n for n in agents]
    return "Plugin installé et activé · " + name + " · " + ", ".join(labels)
