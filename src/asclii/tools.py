"""Outils de l'agent. Le contrôle des droits est refait localement à chaque appel."""

from __future__ import annotations

import json
from collections.abc import Callable

from . import assess, cyber, harness
from . import browser as browsing
from .common import Problem, clip, fingerprint, json_string, redact, safe_text
from .extensions import Program
from .permissions import automatic
from .plugins import install
from .workspace import Workspace, _raw, _text


def spec(name: str, description: str, /, **args) -> dict:
    props = {}
    for key, value in args.items():
        type_name, help_text = value.split(" ", 1)
        props[key] = {"type": type_name, "description": help_text}
    return {
        "type": "function",
        "name": name,
        "description": description,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": props,
            "required": list(props),
            "additionalProperties": False,
        },
    }


BROWSER = spec(
    "browser",
    "Control Chromium. open/window auto-start. Use tabs for tab IDs, snapshot for current references. Each action returns an observation. expect checks visible text. screenshot saves PNG and shares it with compatible models.",
    action="string " + ", ".join(browsing.ACTIONS),
    tab="string Tab ID or empty for current",
    target="string URL for open/window/goto, browser name for start, ref from snapshot or css=selector or text=exact for elements, empty for page",
    value="string Text, key, option, scroll pixels, project file (upload/download/screenshot), expected text (expect), destination ref (drag), Y for point (X in target), or empty",
)
CYBER = spec(
    "cyber",
    "Project inventory and local reports in JSON.",
    action="string " + ", ".join(cyber.ACTIONS),
    target="string Project file or directory, . for root",
    option="string Name for baseline/diff, indicator list file for indicators, otherwise empty",
    output="string Optional new project JSON file or empty",
)
ASSESS = [
    spec(
        "campaign_state",
        "Read the local assessment campaign: scope, aims, observations, leads and issues.",
    ),
    spec(
        "set_aim",
        "Declare one thing the campaign must settle before any conclusion.",
        text="string Objective, one sentence",
    ),
    spec(
        "allow_target",
        "Put one target, host or path pattern inside the campaign scope.",
        target="string Target, host or path pattern",
    ),
    spec(
        "note_observation",
        "Record one observed fact. Anything outside scope stays intel and never becomes an issue.",
        target="string Tested target",
        outcome="string " + ", ".join(assess.OUTCOMES),
        detail="string What was observed, factually",
        witness="string Relative witness file in the project, or empty",
        actor="string Account, session or identity used, or empty",
        method="string Method or tool version, or empty",
    ),
    spec(
        "open_lead",
        "Record a hypothesis and the observations or issues it rests on.",
        hypothesis="string Hypothesis to test next",
        parents="string Comma separated references such as o3,g1, or empty",
    ),
    spec(
        "file_issue",
        "File a graded finding inside scope, bound to supporting observations. Duplicates merge.",
        target="string Target inside declared scope",
        kind="string Short finding type, e.g. access, injection, exposure",
        grade="string " + ", ".join(assess.GRADES),
        claim="string One sentence claim",
        witnesses="string Comma separated observation references such as o2,o5",
    ),
    spec(
        "retest_issue",
        "Re-verify one issue from its stored witnesses alone. Failures retract it.",
        issue="string Issue reference such as g1",
    ),
    spec(
        "attest_aim",
        "Mark an aim proven by re-verified issues only. Retracted ones never count.",
        aim="string Aim reference such as a1 or its exact text",
        issues="string Comma separated confirmed issue references such as g1,g3",
    ),
]
# Champs acceptés vides quand le modèle les omet.
OPTIONAL = {"delegate": ("name",)}
READ = [
    spec("harness_status", "Actions, checks and failures in this turn."),
    spec(
        "verify_file",
        "Check a project file against a specific expected result.",
        path="string Relative file path",
        check="string exists, missing, contains, absent, equals, json or sha256",
        expected="string Expected value, empty for exists/missing/json",
    ),
    spec(
        "list_files",
        "List project files recursively. Paths are relative to the project root.",
        folder="string Directory, use . for root",
        pattern="string Glob such as *.py, or * for all",
    ),
    spec(
        "read_file",
        "Read numbered UTF-8 lines. Do not copy the displayed line numbers into edits.",
        path="string Relative file path",
        start="integer First line, starting at 1",
        count="integer Lines to read, 1 to 600",
    ),
    spec(
        "search",
        "Search for literal text, case insensitive, with path and line numbers.",
        query="string Literal text",
        pattern="string File glob or *",
    ),
    spec(
        "read_saved_output",
        "Read a page of a saved tool result without re-running it.",
        ref="string Reference supplied with result",
        offset="integer Character offset, starts at 0",
    ),
    spec("git_status", "List changes and branch in this project."),
    spec(
        "git_diff",
        "Read a Git diff.",
        target="string uncommitted, staged, head, branch NAME or a commit hash",
    ),
]
WRITE = [
    spec(
        "write_file",
        "Create a UTF-8 file or replace all of a previously read file. Prefer edit_file for changes.",
        path="string Relative path",
        content="string Full contents",
    ),
    spec(
        "edit_file",
        "Replace exact text in a previously read file. Include enough context to match once.",
        path="string Relative path",
        old_text="string Exact original fragment",
        new_text="string Replacement",
        replace_all="boolean Replace every match",
    ),
    spec(
        "delete_file",
        "Remove one previously read UTF-8 project file according to the current approval mode. It remains recoverable with undo.",
        path="string Relative path",
    ),
    spec(
        "move_file",
        "Rename or move one previously read UTF-8 file inside the project, without overwriting an existing file.",
        path="string Current relative path",
        destination="string New relative path",
    ),
    spec(
        "run_shell",
        "Execute a shell command in the project. May require approval. Prefer structured tools for file edits.",
        command="string shell command",
        timeout="integer Seconds, 0 to use local default",
    ),
    spec(
        "start_process",
        "Run a shell service or long check in background, in this terminal.",
        command="string shell command",
        timeout="integer Lifetime in seconds, up to 86400",
    ),
    spec("process_output", "Read output of an asclii background process.", pid="integer Process id"),
    spec("stop_process", "Stop one of your running background processes.", pid="integer Process id"),
]
MCP_TOOLS = [
    spec("mcp_tools", "Show names, descriptions and schemas of connected MCP tools."),
    spec(
        "mcp_call",
        "Call one connected MCP tool according to the current approval mode.",
        server="string Server name",
        tool="string Exact tool name",
        arguments="string JSON object encoded as a string",
    ),
]
DELEGATE = spec(
    "delegate",
    "Ask one independent read-only agent for a second opinion. Costs additional API calls.",
    agent="string One of review, explore, plan, ask",
    task="string Standalone task including all relevant context",
    name="string Short name for the child session, or empty to name it from the task",
)
TERMINALS = spec(
    "terminal_agents",
    "Open separate ASCLII terminals, run independent tasks concurrently and return their answers and session IDs. Each task uses additional API calls.",
    tasks='string JSON array of objects, e.g. [{"agent":"review","task":"Check tests"},{"agent":"code","task":"Implement UI"}]. Optional name per task. The profiles code, debug, test and docs can edit.',
)
PLAN = spec(
    "update_plan",
    "Show a brief plan or progress report to the user.",
    progress="string Checklist of current and remaining actions, use one line per action",
)


class Denied(Problem):
    pass


class Toolbox:
    def __init__(
        self,
        ws: Workspace,
        ui,
        config,
        jobs,
        servers,
        permission,
        *,
        writable=True,
        delegate=None,
        report=False,
        secret="",
        extensions=None,
        browser=None,
        terminal_host=None,
        plugin=None,
    ):
        self.ws = ws
        self.ui = ui
        self.config = config
        self.jobs = jobs
        self.servers = servers
        self.permission = permission
        self.before_action = None
        self.writable = writable
        self.delegate = delegate
        self.report = report
        self.secret = secret
        self.denied = None
        self.observed = {}
        self.extensions = extensions
        self.browser = browser
        self.terminal_host = terminal_host
        self.plugin = plugin
        self.programs = {
            k: v for k, v in (extensions.commands if extensions else {}).items() if isinstance(v, Program)
        }
        self.specs = [*READ, PLAN]
        if self.can_write:
            self.specs.extend(WRITE)
            if terminal_host:
                self.specs.append(TERMINALS)
            if browser is not None:
                self.specs.append(BROWSER)
            if extensions is not None:
                self.specs.append(CYBER)
                self.specs.extend(ASSESS)
            if plugin:
                self.specs.append(
                    spec(
                        "install_plugin",
                        "Install and enable the finished draft.",
                        name="string Plugin name, e.g. stats",
                    )
                )
            elif self.programs:
                self.specs.append(
                    spec(
                        "run_plugin",
                        "Run an installed plugin in the project.",
                        command="string Command name: " + ", ".join(sorted(self.programs)),
                        arguments="string Text after the command",
                    )
                )
            if servers:
                self.specs.extend(MCP_TOOLS)
            if delegate:
                self.specs.append(DELEGATE)
        # Une analyse déléguée consigne ce qu'elle observe dans la campagne locale.
        if self.report and self.permission != "read":
            self.specs.extend(tool for tool in ASSESS if tool["name"] in assess.REPORT)
        self.index = {tool["name"]: tool for tool in self.specs}

    @property
    def can_write(self):
        return self.writable and self.permission != "read"

    def authorize(self, kind: str, description: str, preview: str = "", *, force=False):
        if not self.can_write:
            raise Denied("Session en lecture seule.")
        if preview:
            self.ui.patch(redact(clip(preview, 13000), self.secret))
        if not (force or automatic(self.permission, kind)) and not self.ui.confirm(
            redact(description, self.secret)
        ):
            raise Denied("Action refusée. Ne pas la contourner ni la reproposer à l’identique.")
        if self.before_action:
            self.before_action()

    def validate(self, name: str, args: dict) -> dict:
        if name not in self.index:
            raise Problem("Outil absent ou non autorisé dans ce mode.")
        schema = self.index[name]["parameters"]["properties"]
        types = {"string": str, "integer": int, "boolean": bool}
        # Un champ facultatif omis prend sa valeur vide : le schéma reste strict
        # pour le fournisseur, l'appel local ne casse pas pour autant.
        if isinstance(args, dict) and name in OPTIONAL:
            args = {**{key: "" for key in OPTIONAL[name] if key not in args}, **args}
        if (
            not isinstance(args, dict)
            or args.keys() != schema.keys()
            or any(type(args[k]) is not types[v["type"]] for k, v in schema.items())
        ):
            raise Problem(f"Arguments invalides pour {name}. Format attendu  {json_string(schema)}")
        if self.secret and self.secret in json_string(args):
            raise Problem("Tentative de réutilisation d’une clé bloquée.")
        return args

    def invoke(self, name: str, args: dict, commit: Callable, *, force=False) -> str:
        args = self.validate(name, args)
        try:
            result = self._invoke(name, args, commit, force)
        except Denied:
            self.denied = (name, args)
            raise
        return clip(redact(safe_text(result), self.secret), 180000)

    def run_plugin(self, command, arguments, force=False):
        if command not in self.programs:
            raise Problem("Commande de plugin indisponible.")
        argv = self.programs[command].arguments(arguments)
        self.authorize("shell", f"Exécuter /{command} ?\n" + json_string(argv), force=force)
        self.ui.busy("Plugin · " + command)
        try:
            return self.jobs.start(argv, self.ws.root, self.config.shell_timeout)
        finally:
            self.ui.stop_busy()

    def _invoke(self, name, a, commit, force):
        ws = self.ws
        if self.plugin and self.plugin.get("installed") and name != "update_plan":
            raise Problem("Plugin déjà installé · " + self.plugin["installed"])
        if name == "terminal_agents":
            from .terminal_agents import batch, parse_tasks

            tasks = parse_tasks(self.terminal_host, a["tasks"])
            preview = "\n".join(f"{job['agent']} · {job['task']}" for job in tasks)
            self.authorize(
                "delegate",
                f"Ouvrir {len(tasks)} terminaux ASCLII avec appels API distincts et les droits des profils ?\n"
                + preview,
                force=force,
            )
            return json_string(batch(self.terminal_host, tasks))
        if name == "verify_file":
            return harness.verify(ws, **a)
        if name == "browser":
            action = a["action"]
            if action not in browsing.OBSERVE:
                detail = a["target"]
                if action in ("upload", "download", "screenshot"):
                    detail += " · " + a["value"]
                if action == "screenshot":
                    detail += " · capture transmise au modèle compatible"
                self.authorize(
                    "browser", f"Navigateur · {action} · {a['tab'] or 'actif'} · {detail} ?", force=force
                )
            self.ui.busy("Navigateur · " + action)
            try:
                return self.browser.run(ws, **a)
            finally:
                self.ui.stop_busy()
        if name == "cyber":
            if a["action"] == "baseline" or a["output"]:
                self.authorize(
                    "file", f"Rapport · {a['action']} · {a['output'] or a['option']} ?", force=force
                )
            return cyber.report(ws, self.extensions.home, **a)
        if name in assess.TOOLS:
            if name in ("file_issue", "retest_issue"):
                self.authorize(
                    "file",
                    "Campagne · "
                    + name
                    + " · "
                    + clip(a.get("target") or a.get("issue") or "", 120)
                    + " ?",
                    force=force,
                )
            return json_string(assess.invoke(ws, self.extensions.home, name, a))
        if name == "install_plugin":
            self.authorize("file", "Installer et activer le plugin " + a["name"] + " ?", force=force)
            result = install(
                self.extensions.home, self.extensions.root, self.config, self.plugin, a["name"]
            )
            self.ui.ok(result)
            return result
        if name == "run_plugin":
            return self.run_plugin(a["command"], a["arguments"], force)
        if name == "list_files":
            return "\n".join(ws.files(a["folder"], a["pattern"], 700)) or "Aucun fichier."
        if name == "read_file":
            path = ws.path(a["path"])
            result = ws.read_lines(a["path"], a["start"], a["count"])
            self.observed[path] = result.split("sha256 ", 1)[-1].partition("\n")[0]
            return result
        if name == "search":
            return ws.search(a["query"], a["pattern"])
        if name == "git_status":
            return ws.git("status", "--short", "--branch", "--", ".")
        if name == "git_diff":
            return ws.diff(a["target"]) or "Aucune différence."
        if name == "update_plan":
            self.ui.info(clip(a["progress"], 1800))
            return "Progression affichée."
        if name in ("write_file", "edit_file", "delete_file", "move_file"):
            path = ws.path(a["path"])
            before = _raw(path)
            if before is not None and self.observed.get(path) != fingerprint(_text(before).encode()):
                raise Problem("Lis d’abord la version actuelle de ce fichier avec read_file.")
            if name in ("delete_file", "move_file"):
                if before is None:
                    raise Problem("Fichier à déplacer ou retirer introuvable.")
                change, diff = ws.preview(a["path"], None, before=before, check=True)
                if name == "delete_file":
                    self.authorize("remove", f"Supprimer {change['path']} du projet ?", diff, force=force)
                    commit(change)
                    self.observed.pop(path, None)
                    return "Fichier retiré. Restauration possible avec /undo."
                target = ws.path(a["destination"])
                if target.exists():
                    raise Problem("La destination existe déjà.")
                new = {"path": ws.rel(target), "before": None, "after": change["before"]}
                self.authorize("remove", f"Déplacer {change['path']} vers {new['path']} ?", force=force)
                commit([new, change])
                self.observed[target] = self.observed.pop(path)
                return "Déplacement vérifié · " + new["path"]
            if name == "write_file":
                change, diff = ws.preview(a["path"], a["content"], before=before, check=True)
            else:
                change, diff = ws.edit(a["path"], a["old_text"], a["new_text"], a["replace_all"])
            self.authorize("file", f"Écrire dans {change['path']} ?", diff, force=force)
            commit(change)
            self.observed[path] = fingerprint(ws.read(a["path"]).encode())
            return f"Écriture vérifiée · {change['path']} · {path.stat().st_size} octets."
        if name in ("run_shell", "start_process"):
            bg = name == "start_process"
            timeout = min(
                max(1, a["timeout"] or (3600 if bg else self.config.shell_timeout)), 86400 if bg else 3600
            )
            self.authorize(
                "shell",
                f"Exécuter hors bac à sable avec tes droits ({timeout} s) ?\n{a['command']}",
                force=force,
            )
            self.ui.busy("shell · Ctrl+C pour interrompre")
            try:
                return self.jobs.start(
                    a["command"],
                    ws.root,
                    timeout,
                    background=bg,
                    preview=self.ui.preview if self.ui.interactive else None,
                )
            finally:
                self.ui.stop_busy()
        if name in ("process_output", "stop_process"):
            proc = self.jobs.select(str(a["pid"]))[0]
            if proc.cwd != ws.root:
                raise Problem("Ce processus appartient à un autre projet.")
            if name == "stop_process":
                self.authorize("shell", f"Arrêter le processus {proc.pid} ?", force=force)
                proc.stop()
            return proc.report()
        if name == "mcp_tools":
            return json_string({n: list(s.tools.values()) for n, s in self.servers.items()})
        if name == "mcp_call":
            server = self.servers.get(a["server"])
            if not server:
                raise Problem("Serveur MCP non connecté.")
            args = json.loads(a["arguments"])
            self.authorize(
                "mcp", f"Appeler {a['server']} / {a['tool']} ?\n" + json_string(args), force=force
            )
            return server.call(a["tool"], args)
        if name == "delegate" and self.delegate:
            if a["agent"] not in ("review", "explore", "plan", "ask"):
                raise Problem("Choisis un agent de lecture.")
            self.authorize(
                "delegate",
                f"Lancer un agent {a['agent']}"
                + (" « " + a["name"] + " »" if a["name"] else "")
                + f" avec facturation distincte ?\n{a['task']}",
                force=force,
            )
            return self.delegate(a["agent"], a["task"], name=a["name"])
        raise Problem("Outil inconnu.")


def action_label(name, args):
    if name in assess.TOOLS:
        return "Campagne · " + name
    if name in ("browser", "cyber"):
        return ("Navigateur" if name == "browser" else "Cyber") + " · " + clip(args["action"], 32)
    if name == "harness_status":
        return "Journal du tour"
    if name == "verify_file":
        return "Contrôle · " + clip(args["path"], 200)
    action = {
        "list_files": "Fichiers",
        "read_file": "Lecture",
        "read_saved_output": "Extrait local",
        "search": "Recherche",
        "write_file": "Écriture",
        "edit_file": "Édition",
        "delete_file": "Suppression",
        "move_file": "Déplacement",
        "run_shell": "shell",
        "terminal_agents": "Sous-agents · terminaux",
        "start_process": "Terminal",
        "git_status": "Git · état",
        "git_diff": "Git · diff",
        "delegate": "Agent",
        "update_plan": "Plan",
        "process_output": "Sortie",
        "stop_process": "Arrêt",
        "mcp_tools": "Outils MCP",
        "mcp_call": "MCP",
        "install_plugin": "Installation du plugin",
        "run_plugin": "Plugin",
    }.get(name, name)
    detail = next(
        (
            str(args[k])
            for k in ("path", "query", "agent", "command", "pid", "tool", "target", "pattern", "name")
            if k in args
        ),
        "",
    )
    return action + ("  " + clip(detail, 260) if detail else "")
