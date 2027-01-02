from __future__ import annotations

import json
import re
from collections import defaultdict

from ..common import Problem, identifier, json_string, load_json, redact, split_first, write_json
from ..extensions import MCP, Program, parse_mcp
from ..plugins import activate, build
from ..updates import _lock
from . import command
from .verbs import DETAILS

GROUP = "Extensions"


@command(
    "help",
    "Système",
    "Voir les commandes et chercher par mot-clé",
    "",
    "[nom | recherche]",
    detail=DETAILS["help"],
)
def help_command(a, arg, key):
    term = arg.lower().lstrip("/")
    if not term and a.ui.interactive and a.in_loop:
        rows = [("/" + k, desc) for k, desc in a.registry.suggestions(a, "")]
        picked = a.ui.pick("Commandes ASCLII", rows)
        if picked:
            item = a.registry.lookup.get(picked[1:])
            if item and item.usage:
                a.ui.info(picked + " " + item.usage)
            a.draft = picked + (" " if item and item.usage else "")
        return
    if term == "all":
        term = ""
    head, sub = split_first(term)
    if sub and (item := a.registry.lookup.get(head)) and item.detail:
        rows = [row for row in item.detail if sub in " ".join(row).lower()] or item.detail
        a.ui.heading("/" + item.name + " " + sub)
        a.ui.table(("Après /" + item.name, "Ce que ça fait"), rows, kind="help")
        return
    if term in a.registry.lookup:
        cmd = a.registry.lookup[term]
        a.ui.heading("/" + cmd.name + " " + cmd.usage)
        a.ui.info(cmd.help)
        if cmd.detail:
            a.ui.table(("Après /" + cmd.name, "Ce que ça fait"), cmd.detail, kind="help")
        if cmd.aliases:
            a.ui.info("Alias · " + "  ".join("/" + k for k in cmd.aliases))
        return
    groups = defaultdict(list)
    for name, item in sorted(a.registry.commands.items()):
        if term in " ".join((name, item.group, item.help, item.usage, *item.aliases)).lower():
            groups[item.group].append(("/" + name, item.help))
    for k in a.ext.commands:
        if term in k:
            entry = a.ext.commands[k]
            if isinstance(entry, Program):
                groups[GROUP].append(("/" + k, "Plugin · " + entry.folder.name))
            else:
                groups["Projet · Markdown"].append(("/" + k, "Commande Markdown"))
    for k in a.cfg.presets:
        if term in k:
            groups["Préréglages"].append(("/" + k, "Préréglage utilisateur"))
    if not groups:
        a.ui.info("Aucune commande correspondante.")
        return
    a.ui.heading(
        f"ASCLII · {len(a.registry.commands)} commandes · {len(a.registry.lookup) - len(a.registry.commands)} alias"
    )
    for group, rows in groups.items():
        a.ui.table((group, "Action"), rows, kind="help")
    a.ui.info("/help nom pour les arguments · / pour filtrer · @fichier pour joindre · ! pour shell")


@command("exit", "Système", "Quitter et conserver la session", "q")
def exit_cli(a, arg, key):
    a.running = False
    if a.s.revision:
        a.ui.info(f"Reprise · asclii resume {a.s.short}")


@command(
    "memory",
    GROUP,
    "Gérer les notes locales de ce projet",
    "",
    "[add texte | remove n | on | off | clear]",
    detail=DETAILS["memory"],
)
def memories(a, arg, key):
    path = a.store.memory_path(a.ws.root)
    notes = load_json(path, [])
    op, text = split_first(arg)
    if op in ("on", "off"):
        a.cfg.memory = op == "on"
        a.configure()
    elif op == "add" and text:
        if len(text) > 2000 or redact(text, a.client.key) != text:
            raise Problem("Note trop longue ou sensible.")
        if text not in notes:
            notes.append(text)
        write_json(path, notes)
    elif op == "remove" and text.isdigit() and 1 <= int(text) <= len(notes):
        notes.pop(int(text) - 1)
        write_json(path, notes)
    elif op == "clear":
        if a.approve("Effacer les notes de ce projet ?"):
            notes = []
            write_json(path, notes)
    elif op not in ("", "list"):
        raise Problem("Exemple  /memory add Les tests utilisent pytest.")
    a.ui.info("Mémoire du projet · " + ("activée" if a.cfg.memory else "désactivée"))
    for n, item in enumerate(notes, 1):
        a.ui.info(f"{n}  {item}")


@command(
    "presets",
    GROUP,
    "Créer ou utiliser des commandes personnelles",
    "",
    "[add nom texte | run nom [arguments] | remove nom]",
    detail=DETAILS["presets"],
)
def presets(a, arg, key):
    op, tail = split_first(arg)
    name, text = split_first(tail)
    if op in ("add", "set", "save"):
        identifier(name)
        if name in a.registry.lookup or name in a.ext.commands:
            raise Problem("Cette commande existe déjà.")
        if not text or len(text) > 12000 or redact(text, a.client.key) != text:
            raise Problem("Préréglage vide, trop long ou sensible.")
        a.cfg.presets[name] = text
        a.configure()
        a.ui.ok("Commande disponible · /" + name)
    elif op in ("del", "remove", "delete"):
        a.cfg.presets.pop(name, None)
        a.configure()
        a.ui.ok("Préréglage retiré.")
    elif op == "run":
        return a.run_preset(name, text)
    elif op in ("", "list"):
        a.ui.table(("Commande", "Modèle de texte"), [("/" + k, v) for k, v in a.cfg.presets.items()])
        a.ui.info("Exemple  /presets add bilan /status")
    else:
        return a.run_preset(op, tail)


@command(
    "skills",
    GROUP,
    "Découvrir les compétences Markdown et en joindre une au tour",
    "",
    "[nom [demande]]",
    detail=DETAILS["skills"],
)
def skills(a, arg, key):
    name, task = split_first(arg)
    if not name or name == "list":
        if not a.ext.skills:
            a.ui.info(
                "Ajoute .asclii/skills/nom/SKILL.md ou .agents/skills/nom/SKILL.md dans le projet, puis /reload."
            )
            return
        name = a.ui.pick("Compétences", [(n, str(p)) for n, p in a.ext.skills.items()])
        if not name:
            return
    content = a.ext.skill(name)
    a.attachments.append({"name": "skill/" + name, "type": "text", "text": redact(content, a.client.key)})
    a.ui.ok(f"Compétence jointe · {name}")
    if task:
        return a.ask(task)


@command(
    "plugins",
    GROUP,
    "Créer ou adapter un plugin avec le modèle actif et gérer les extensions",
    "",
    "[add source ou demande [--i consignes] | update nom [--i consignes] | list | enable nom | disable nom]",
    detail=DETAILS["plugins"],
)
def plugins(a, arg, key):
    op, name = split_first(arg)
    if op in ("add", "install", "create"):
        return build(a, name)
    if op == "update":
        name, _, request = name.partition(" ")
        if not name:
            raise Problem("Utilise /plugins update nom [--i consignes].")
        return build(a, request, name)
    if op in ("enable", "disable"):
        a.idle()
        if name not in a.ext.plugins:
            raise Problem("Extension inconnue.")
        with _lock(a.store.home / "plugins.lock"):
            a.ext = activate(a.store.home, a.ws.root, a.cfg, name, op == "enable")
        if a.s.agent not in a.ext.agents:
            a.s.agent = "code"
        a.ui.refresh()
    elif op not in ("", "list"):
        raise Problem("Utilise /plugins add, update, list, enable ou disable.")
    if a.ext.plugins:
        a.ui.table(
            ("Extension", "État"),
            [
                (p, a.ext.errors.get(p) or ("active" if p in a.cfg.enabled_plugins else "inactive"))
                for p in a.ext.plugins
            ],
        )
    a.ui.info(f"Modèle · {a.s.model} · {a.store.home / 'plugins'}")
    a.ui.info("/plugins add <source ou demande> [--i consignes d’installation]")
    a.ui.info("Optionnel · /plugins add mon-plugin.zip --i Utilise Python et nomme la commande /bilan")


@command(
    "hooks",
    GROUP,
    "Configurer les commandes shell avant ou après un tour",
    "",
    "[add before|after commande | enable | disable | remove événement]",
    detail=DETAILS["hooks"],
)
def hooks(a, arg, key):
    action, tail = split_first(arg)
    event, cmd = split_first(tail)
    if action not in ("", "list"):
        if event not in ("before", "after"):
            raise Problem("Choisis un événement before ou after.")
        if action == "add" and cmd:
            if redact(cmd, a.client.key) != cmd:
                raise Problem("Secret détecté dans le hook.")
            a.cfg.hooks[event] = {"command": cmd, "enabled": False}
        elif action == "remove":
            a.cfg.hooks.pop(event, None)
        elif action in ("enable", "disable") and event in a.cfg.hooks:
            a.cfg.hooks[event]["enabled"] = action == "enable"
        else:
            raise Problem("Utilise /hooks add before commande puis /hooks enable before.")
        a.configure()
    a.ui.table(
        ("Événement", "État", "Commande"),
        [(k, "actif" if v["enabled"] else "off", v["command"]) for k, v in a.cfg.hooks.items()],
    )
    a.ui.info("Les hooks demandent confirmation sauf en mode full.")


@command(
    "mcp",
    GROUP,
    "Gérer des serveurs MCP stdio ou HTTPS",
    "",
    "[add nom cible | connect nom | login nom VARIABLE | tools | call nom outil {…} | disconnect nom | remove nom]",
    detail=DETAILS["mcp"],
)
def mcp(a, arg, key):
    op, tail = split_first(arg)
    name, rest = split_first(tail)
    if op == "add":
        identifier(name)
        if not rest or redact(rest, a.client.key) != rest:
            raise Problem("Cible MCP absente ou sensible.")
        if name in a.cfg.mcp:
            raise Problem("Ce nom de serveur est déjà utilisé.")
        a.cfg.mcp[name] = parse_mcp(rest)
        a.configure()
        a.ui.ok(f"Configuration enregistrée. /mcp connect {name} pour démarrer.")
    elif op in ("login", "logout", "connect", "on", "off", "disconnect", "remove", "call"):
        if name not in a.cfg.mcp:
            raise Problem("Serveur non configuré. Consulte /mcp.")
        if op == "call":
            tool, _, raw = rest.partition(" ")
            if name not in a.servers:
                raise Problem(f"Utilise /mcp connect {name}.")
            if a.permission == "read":
                raise Problem("Mode lecture seule.")
            payload = json.loads(raw or "{}")
            if a.approve(f"Appeler {name} / {tool} ?\n" + json_string(payload)):
                a.ui.info(a.servers[name].call(tool, payload))
            return
        if name in a.servers:
            a.servers.pop(name).close()
        if op == "remove":
            a.cfg.mcp.pop(name)
            a.configure()
        elif op in ("login", "logout"):
            if op == "login":
                if not re.fullmatch(r"[a-zA-Z_][A-Za-z0-9_]{1,63}", rest) or "OPENAI" in rest.upper():
                    raise Problem("Indique uniquement le nom d’une variable d’environnement dédiée.")
                a.cfg.mcp[name]["token_env"] = rest
            else:
                a.cfg.mcp[name].pop("token_env", None)
            a.configure()
        elif op in ("connect", "on"):
            if a.permission == "read":
                raise Problem("Lecture seule. /permission ask avant une connexion MCP.")
            config = a.cfg.mcp[name]
            if not a.approve("Activer ce serveur MCP dans le dossier courant ?\n" + json_string(config)):
                return
            a.servers[name] = MCP(name, config, a.ws.root)
            a.ui.ok(f"{name} · {len(a.servers[name].tools)} outils")
    elif op == "tools":
        a.ui.table(
            ("Serveur", "Outil", "Description"),
            [
                (n, k, v.get("description", "")[:140])
                for n, s in a.servers.items()
                for k, v in s.tools.items()
            ],
        )
        return
    elif op not in ("", "list", "status"):
        raise Problem("Consulte /help mcp.")
    if not a.cfg.mcp:
        a.ui.info('Aucun serveur. /mcp add nom ["programme.exe","argument"] puis /mcp connect nom')
    else:
        a.ui.table(
            ("Serveur", "Connexion", "Transport"),
            [
                (n, "actif" if n in a.servers else "inactif", "HTTP" if "url" in cfg else "stdio")
                for n, cfg in a.cfg.mcp.items()
            ],
        )
