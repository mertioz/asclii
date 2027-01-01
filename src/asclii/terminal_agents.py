"""Une fenêtre de terminal et une session ASCLII indépendante par tâche."""

from __future__ import annotations

import json
import os
import secrets
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .common import Problem, json_string, new_child_env, redact
from .meter import guard, inherit_budget
from .models import model_info, provider_for
from .state import Session, Store

_CHANNEL = "ASCLII_TERMINAL_CHANNEL"


def parse_tasks(app, raw):
    raw = raw.strip()
    if raw.startswith(("[", "{")):
        jobs = json.loads(raw)
        if isinstance(jobs, dict):
            jobs = [jobs]
    else:
        first, _, task = raw.partition(" ")
        if first.lower() in app.ext.agents:
            jobs = [{"agent": first, "task": task}]
        else:
            jobs = [{"agent": "code", "task": raw}]
    if not isinstance(jobs, list) or not jobs:
        raise Problem("Donne une demande ou une liste de tâches JSON.")
    result = []
    for job in jobs:
        if (
            not isinstance(job, dict)
            or not set(job) <= {"task", "name", "agent"}
            or not all(isinstance(v, str) for v in job.values())
            or not job.get("task", "").strip()
        ):
            raise Problem("Chaque tâche contient task, et éventuellement agent et name.")
        role = app.resolve_agent(job.get("agent", "code"))
        task = job["task"].strip()
        name = " ".join(job.get("name", "").split())[:55]
        combined = name + "\n" + task
        if (
            len(task) > 800000
            or redact(combined) != combined
            or any(c.key and c.key in combined for c in app.client.chain)
        ):
            raise Problem("Tâche trop longue ou contenant une clé.")
        result.append({"agent": role, "task": task, "name": name})
    return result


def terminal_command():
    args = [sys.executable]
    if not getattr(sys, "frozen", False):
        args.extend(
            [
                "-IB",
                "-c",
                "import sys; sys.path.insert(0,sys.argv.pop(1)); from asclii.main import main; raise SystemExit(main())",
                str(Path(__file__).resolve().parents[1]),
            ]
        )
    args.append("--terminal-worker")
    if os.name == "nt":
        return args
    for program, flags in (
        ("konsole", ["--separate", "-e"]),
        ("alacritty", ["-e"]),
        ("kitty", []),
        ("xterm", ["-e"]),
        ("gnome-terminal", ["--wait", "--"]),
        ("x-terminal-emulator", ["-e"]),
    ):
        if binary := shutil.which(program):
            return [binary, *flags, *args]
    raise Problem("Aucun terminal graphique compatible trouvé.")


def _launch(args, cwd, channel):
    env = {**new_child_env(), _CHANNEL: channel}
    options = (
        {"creationflags": subprocess.CREATE_NEW_CONSOLE}
        if os.name == "nt"
        else {
            "start_new_session": True,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
    )
    return subprocess.Popen(args, cwd=cwd, env=env, **options)


def _exchange(args, cwd, options, stop):
    # La ligne de commande ne contient ni le texte de la demande ni les clés.
    # Le jeton de rendez-vous local est à usage unique et ne sert qu'au démarrage.
    token = secrets.token_hex(32)
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(0.25)
        proc = _launch(args, cwd, f"{server.getsockname()[1]}:{token}")
        threading.Thread(target=proc.wait, daemon=True).start()
        deadline = time.monotonic() + 25
        while not stop.is_set():
            if proc.poll() not in (None, 0) or time.monotonic() >= deadline:
                raise Problem("Le terminal n’a pas pu démarrer. Vérifie la session graphique.")
            try:
                connection, _ = server.accept()
            except TimeoutError:
                continue
            with connection:
                connection.settimeout(4)
                with connection.makefile("rb") as reader:
                    if not secrets.compare_digest(reader.readline(66), (token + "\n").encode()):
                        continue
                    server.close()
                    connection.sendall((json_string(options) + "\n").encode())
                    while not select.select([connection], [], [], 0.5)[0]:
                        if stop.is_set():
                            raise Problem("Suivi interrompu. Consulte /subagents.")
                    reply = reader.readline(65536)
                    if not reply:
                        raise Problem("Fenêtre fermée avant la réponse. Consulte /subagents.")
                    return json.loads(reply)
        raise Problem("Suivi interrompu.")


def batch(app, tasks):
    """Le nombre de missions est libre. Les places disponibles règlent le parallélisme."""
    if model_info(app.s.model)["api"] not in ("responses", "chat_completions"):
        raise Problem("Sélectionne un modèle de conversation.")
    app.client.require_key()
    guard(app.s, app.s.model, fast=app.s.fast)
    cmd = terminal_command()
    if not app.s.revision:
        app.saved()
    prepared = []
    for task in tasks:
        role = task["agent"]
        child = Session(app.s.cwd, app.s.model, app.s.effort, role, parent=app.s.id)
        child.name = task["name"] or role + " · " + " ".join(task["task"].split())[:55]
        inherit_budget(app.s, child, len(tasks))
        prepared.append(
            (
                child,
                {
                    "home": str(app.store.home),
                    "session": child.id,
                    "task": task["task"],
                    "keys": [c.key for c in app.client.chain],
                    "permission": app.permission if app.ext.agents[role][2] else "read",
                    "organization": app.cfg.organization,
                    "project": app.cfg.project,
                    "max_steps": app.cfg.max_steps,
                    "max_output_tokens": app.cfg.max_output_tokens,
                    "optimization": app.cfg.optimization,
                },
            )
        )
    stop = threading.Event()
    pool = ThreadPoolExecutor(thread_name_prefix="terminal-asclii")
    results = [None] * len(tasks)
    app.ui.busy(f"Sous-agents · 0/{len(tasks)}", phase="think")
    try:

        def run(child, options):
            if stop.is_set():
                raise Problem("Lancement annulé.")
            app.store.save(child)
            return _exchange(cmd, child.cwd, options, stop)

        futures = {pool.submit(run, child, options): i for i, (child, options) in enumerate(prepared)}
        for count, future in enumerate(as_completed(futures), 1):
            index = futures[future]
            child = prepared[index][0]
            try:
                reply = future.result()
            except (OSError, ValueError, Problem, subprocess.SubprocessError) as exc:
                reply = {"error": app.ui.clean(str(exc))}
            if child.revision:
                child = app.store.get(child.id)
                app.s.note_child(child)
                app.saved()
            result = {
                "session": child.id,
                "agent": child.agent,
                "name": child.name,
                "model": child.model,
                "usage": child.usage_total(),
                "pending": bool(child.pending),
            }
            if reply.get("ok") and child.last and not child.pending:
                result["answer"] = child.last
            else:
                result["error"] = reply.get("error") or "Aucune réponse finale."
            results[index] = result
            app.ui.set_busy(f"Sous-agents · {count}/{len(tasks)}")
    finally:
        stop.set()
        pool.shutdown(wait=False, cancel_futures=True)
        app.ui.stop_busy()
    return results


def worker():
    """Point d’entrée de la nouvelle console. La demande est transmise comme texte."""
    from .application import App
    from .provider import make_client
    from .ui import UI

    port, _, token = os.environ.pop(_CHANNEL, "").partition(":")
    if not port.isdigit() or len(token) != 64:
        raise Problem("Terminal sans demande ASCLII.")
    with socket.create_connection(("127.0.0.1", int(port)), timeout=15) as conn:
        conn.sendall((token + "\n").encode())
        with conn.makefile("rb") as stream:
            options = json.loads(stream.readline())
        store = Store(Path(options["home"]))
        session = store.get(options["session"])
        cfg = store.config
        for key in ("organization", "project", "max_steps", "max_output_tokens", "optimization"):
            cfg.temporary(key, options[key])
        ui = UI(cfg)
        client = make_client(provider_for(session.model), options["keys"][0], cfg)
        client.home = store.home
        client.configure_keys(options["keys"], cfg)
        app = App(store, ui, session, client=client, permission=options["permission"])
        app.terminal_child = True
        try:
            ui.heading(f"ASCLII · {session.agent} · {session.short} · {session.model}")
            ui.info(options["task"])
            app.ask(options["task"])
            reply = {"ok": True}
        except (KeyboardInterrupt, Exception) as exc:
            reply = {"error": ui.clean(str(exc) or "Travail interrompu")[:1500]}
            ui.error(reply["error"])
        finally:
            app.close()
        try:
            conn.sendall((json_string(reply) + "\n").encode())
        except OSError:
            ui.info("Suivi détaché. Résultat enregistré dans la session " + session.short)
    if sys.stdin.isatty():
        try:
            input("Entrée pour fermer la fenêtre… ")
        except (EOFError, KeyboardInterrupt):
            pass
    return 0 if reply.get("ok") else 1
