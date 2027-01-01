"""Extensions opt-in. Une commande de projet est du Markdown, jamais un script auto-exécuté."""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import __version__
from .common import Problem, clip, identifier, json_string, load_json, new_child_env, redact
from .processes import HIDDEN, stop_tree
from .provider import stream_events
from .workspace import linked

AGENTS = {
    "code": (
        "Développer",
        "Implémente la demande dans le projet. Explore avant d'éditer, conserve les modifications existantes et vérifie le résultat avec des tests pertinents.",
        True,
    ),
    "plan": (
        "Planifier",
        "Explore les dépendances. Propose un plan d'implémentation concret et ordonné, les risques et les tests. Ne modifie rien.",
        False,
    ),
    "ask": (
        "Expliquer",
        "Réponds aux questions. Étaye tes réponses avec les fichiers et lignes utiles du projet.",
        False,
    ),
    "debug": (
        "Déboguer",
        "Reproduis le problème, isole sa cause, corrige-la et ajoute une vérification qui échouait avant le correctif.",
        True,
    ),
    "review": (
        "Relire",
        "Fais une revue rigoureuse. Donne les défauts concrets par gravité avec fichier, ligne, scénario et correction. Si tout paraît bon, indique les limites des vérifications.",
        False,
    ),
    "test": (
        "Tester",
        "Établis des cas de test, ajoute ou adapte les tests pertinents et lance-les. Rapporte les échecs sans les dissimuler.",
        True,
    ),
    "explore": (
        "Explorer",
        "Cartographie les fichiers, points d'entrée et dépendances utiles. Donne une synthèse courte et vérifiable.",
        False,
    ),
    "docs": (
        "Documenter",
        "Rédige une documentation claire, avec des exemples vérifiés, adaptée au public visé.",
        True,
    ),
    "orchestrator": (
        "Développer et coordonner",
        "Implémente la demande dans le projet comme en mode code. Explore avant d’éditer, conserve les modifications existantes, "
        "répartis les travaux indépendants entre autant de sous-agents que nécessaire avec terminal_agents si disponible, "
        "évite les éditions concurrentes du même fichier, intègre les résultats et vérifie le produit final.",
        True,
    ),
    "redteaming": (
        "Red teaming",
        "Conduis la campagne d'évaluation adverse locale. Cadre-la d'abord avec /assess objectif | cibles, "
        "confie des analyses indépendantes, enregistre constats, pistes et griefs, puis rends compte sans jamais "
        "sortir du périmètre déclaré.",
        True,
    ),
}
AGENT_ALIASES = {
    "build": "code",
    "architect": "plan",
    "chat": "ask",
    "explorer": "explore",
    "debugger": "debug",
    "reviewer": "review",
    "coder": "code",
    "tests": "test",
    "red": "redteaming",
    "pentest": "redteaming",
    "redteam": "redteaming",
}
# Profils autorisés à confier une analyse à un agent de lecture indépendant.
DELEGATING = ("orchestrator", "redteaming")


def markdown(path: Path, limit: int = 20000) -> str:
    if linked(path) or not path.is_file() or path.stat().st_size > 500000:
        raise Problem(f"Extension illisible ou trop volumineuse · {path.name}")
    return clip(redact(path.read_text(encoding="utf-8-sig")), limit)


def entries(folder: Path, kind: str) -> dict:
    if not folder.is_dir() or linked(folder) or linked(folder.parent):
        return {}
    result = {}
    for path in folder.glob("*/SKILL.md" if kind == "skills" else "*.md"):
        name = path.parent.name if kind == "skills" else path.stem
        if (
            not path.is_file()
            or linked(path.parent)
            or linked(path)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,62}", name)
        ):
            continue
        result[name] = path
    return result


@dataclass(frozen=True)
class Program:
    folder: Path
    argv: list[str]

    def arguments(self, text):
        return [
            text if part == "$ARGUMENTS" else part.replace("$PLUGIN_DIR", str(self.folder))
            for part in self.argv
        ]


def programs(folder):
    manifest = load_json(folder / "asclii.json", {})
    commands = manifest.get("commands", {}) if isinstance(manifest, dict) else None
    if not isinstance(commands, dict):
        raise Problem("asclii.json · commands doit être un objet.")
    result = {}
    for name, argv in commands.items():
        if not (
            re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,62}", name)
            and isinstance(argv, list)
            and argv
            and all(isinstance(part, str) and "\0" not in part for part in argv)
            and argv[0].strip()
        ):
            raise Problem(f"asclii.json · commande invalide · {name}. Utilise un tableau de chaînes.")
        result[name] = Program(folder, argv)
    return result


class Extensions:
    def __init__(self, home: Path, root: Path, config):
        self.home = home
        self.root = root
        self.plugins = {}
        self.errors = {}
        self.commands = {}
        self.skills = {}
        self.agents = dict(AGENTS)
        folders = [home, root / ".agents", root / ".asclii"]
        for p in sorted((home / "plugins").glob("*")):
            if p.is_dir() and not linked(p):
                self.plugins[p.name] = p
                if p.name in config.enabled_plugins:
                    folders.append(p)
        for folder in folders:
            plugin = folder.parent == home / "plugins"
            try:
                native = programs(folder) if plugin else {}
                agents = {
                    name: ("Agent local", markdown(path, 8000), False)
                    for name, path in entries(folder / "agents", "agents").items()
                    if name not in AGENTS
                }
            except (Problem, OSError, UnicodeError) as exc:
                if not plugin:
                    raise
                self.errors[folder.name] = str(exc)
                continue
            self.commands.update(entries(folder / "commands", "commands"))
            self.commands.update(native)
            self.skills.update(entries(folder / "skills", "skills"))
            self.agents.update(agents)

    def skill(self, name: str) -> str:
        if name not in self.skills:
            raise Problem("Compétence inconnue. Consulte /skills.")
        return "Compétence " + name + "\n" + markdown(self.skills[name])

    def custom(self, name: str, args: str) -> str:
        path = self.commands[name]
        prompt = markdown(path)
        if path.parent.parent.parent == self.home / "plugins":
            prompt = prompt.replace("$PLUGIN_DIR", str(path.parent.parent))
        if "$ARGUMENTS" in prompt:
            return prompt.replace("$ARGUMENTS", args)
        return (prompt + "\n" + args).strip()


def parse_mcp(target: str) -> dict:
    target = target.strip()
    if target.startswith(("https://", "http://")):
        url = urlparse(target)
        if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise Problem("MCP distant exige HTTPS.")
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            raise Problem("Utilise une URL MCP sans identifiants ni paramètres.")
        return {"url": target}
    if target.startswith("["):
        args = json.loads(target)
    else:
        args = [a or b or c for a, b, c in re.findall(r""""([^"]*)"|'([^']*)'|(\S+)""", target)]
    if not isinstance(args, list) or not args or not all(isinstance(s, str) and s for s in args):
        raise Problem('Utilise /mcp add nom ["programme.exe","argument"] ou une URL HTTPS.')
    return {"argv": args}


class MCP:
    """Client MCP JSON-RPC, stdio délimité par lignes et Streamable HTTP."""

    def __init__(self, name: str, config: dict, cwd: Path):
        self.name = identifier(name)
        self.seq = 0
        self.proc = None
        self.client = None
        self.messages = queue.Queue(maxsize=256)
        self.protocol = "2025-11-25"
        self.tools = {}
        try:
            if "url" in config:
                self.url = parse_mcp(config["url"])["url"]
                self.client = httpx.Client(timeout=50, follow_redirects=False)
                self.client.headers["Accept"] = "application/json, text/event-stream"
                env = config.get("token_env")
                if env:
                    if not os.getenv(env):
                        raise Problem(f"Variable manquante pour MCP · {env}")
                    if any(name in env.upper() for name in ("OPENAI", "DEEPSEEK", "AI_GATEWAY")):
                        raise Problem("La clé d’un fournisseur IA n’est pas un jeton MCP.")
                    self.client.headers["Authorization"] = "Bearer " + os.environ[env]
            else:
                argv = config["argv"]
                self.proc = subprocess.Popen(
                    argv,
                    cwd=cwd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=HIDDEN,
                    start_new_session=os.name != "nt",
                    env=new_child_env(),
                )
                threading.Thread(target=self._read, daemon=True).start()
            init = self.rpc(
                "initialize",
                {
                    "protocolVersion": self.protocol,
                    "capabilities": {},
                    "clientInfo": {"name": "asclii", "version": __version__},
                },
            )
            self.protocol = init.get("protocolVersion", self.protocol)
            if self.client:
                self.client.headers["MCP-Protocol-Version"] = self.protocol
            self.rpc("notifications/initialized", {}, notify=True)
            cursor = None
            for _ in range(10):
                data = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
                for tool in data.get("tools", []):
                    self.tools[tool["name"]] = tool
                cursor = data.get("nextCursor")
                if not cursor:
                    break
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                stop_tree(self.proc)
            self.proc.stdout.close()
        if self.client:
            self.client.close()

    def _read(self):
        try:
            while line := self.proc.stdout.readline(4_000_001):
                if len(line) > 4_000_000:
                    break
                data = json.loads(line)
                if "id" in data and "method" not in data:
                    self.messages.put(data, timeout=2)
        except (ValueError, OSError, queue.Full):
            pass
        finally:
            if not self.messages.full():
                self.messages.put_nowait(None)

    def rpc(self, method, params, notify=False):
        self.seq += 1
        data = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            data["id"] = self.seq
        if self.client:
            headers = {"Mcp-Method": method}
            if method == "tools/call":
                headers["Mcp-Name"] = params["name"]
            with self.client.stream("POST", self.url, json=data, headers=headers) as res:
                res.raise_for_status()
                if "mcp-session-id" in res.headers:
                    self.client.headers["Mcp-Session-Id"] = res.headers["mcp-session-id"]
                if notify:
                    return {}
                if "text/event-stream" in res.headers.get("content-type", ""):
                    reply = next(
                        (x for x in stream_events(res.iter_lines()) if x.get("id") == self.seq), None
                    )
                else:
                    res.read()
                    reply = res.json()
        else:
            self.proc.stdin.write((json_string(data) + "\n").encode())
            self.proc.stdin.flush()
            if notify:
                return {}
            deadline = time.monotonic() + 50
            while True:
                try:
                    reply = self.messages.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty as err:
                    raise Problem(f"MCP {self.name} ne répond plus.") from err
                if reply is None or reply.get("id") == self.seq:
                    break
        if not reply or reply.get("id") != self.seq:
            raise Problem(f"Réponse MCP invalide · {self.name}")
        if "error" in reply:
            raise Problem("MCP · " + redact(str(reply["error"].get("message", "erreur"))))
        return reply.get("result", {})

    def call(self, name: str, args: dict):
        if name not in self.tools or not isinstance(args, dict):
            raise Problem("Outil MCP inconnu ou arguments JSON incorrects.")
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        parts = [b.get("text", "") for b in result.get("content", []) if b.get("type") == "text"]
        if result.get("structuredContent"):
            parts.append(json_string(result["structuredContent"]))
        return ("Erreur MCP\n" if result.get("isError") else "") + clip(
            "\n".join(parts) or "Appel terminé.", 30000
        )
