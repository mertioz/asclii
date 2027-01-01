"""Processus local indépendant du terminal. Échanges privés via deux tubes anonymes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from .common import Problem, json_string, new_child_env
from .permissions import ApprovalExpired
from .ui import UI


class WorkerUI(UI):
    attached = True
    detach = False

    def emit(self, event, **fields):
        if not self.attached:
            return
        if event == "working" and self.host and self.host.s.last_usage:
            fields["last_usage"] = self.host.s.last_usage
        try:
            print(json_string({"type": event, **fields}), flush=True)
            if self.detach and event == "continu_started":
                self.attached = False
        except OSError:
            self.attached = False

    def confirm(self, text):
        self.emit("confirm", text=self.clean(text))
        reply = sys.stdin.readline() if self.attached else ""
        if not reply:
            raise ApprovalExpired("Approbation requise. Utilise /continue dans un terminal.")
        return reply.strip() == "yes"


def worker():
    from .application import App
    from .engine import Engine
    from .models import provider_for
    from .provider import make_client
    from .state import Store

    options = json.loads(sys.stdin.readline())
    store = Store(Path(options["home"]))
    s = store.get(options["session"])
    if s.revision != options["revision"] or not s.pending.get("continu"):
        return 2
    cfg = store.config
    cfg.max_steps = options["steps"]
    cfg.organization, cfg.project = options["org"], options["project"]
    ui = WorkerUI(cfg, json_mode=True, plain=True, interactive=False)
    ui.detach = options["detach"]
    client = make_client(provider_for(s.model), options["keys"][0], cfg)
    client.home = store.home
    client.configure_keys(options["keys"], cfg)
    app = App(store, ui, s, permission=options["permission"], client=client)
    ui.interactive = not options["detach"]
    try:
        agent = s.pending["agent"]
        box = app.toolbox(agent, plugin=s.pending.get("plugin"))
        result = Engine(store, client, ui, box, app.ext).run(s)
        if result and app.ext.agents.get(agent, ("", "", False))[2]:
            app.run_hook("after")
        return 0
    except Exception as exc:
        ui.error(str(exc) or type(exc).__name__)
        return 1
    finally:
        app.close()


def launch(app, session, detach):
    from .continuous import running

    if running(app.store.home, session.pending["continu"]):
        raise Problem("Ce tour est déjà en cours. Consulte /continu status.")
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
    args.append("--continu-worker")
    options = {
        "session": session.id,
        "home": str(app.store.home),
        "revision": session.revision,
        "detach": detach,
        "permission": app.permission,
        "keys": [c.key for c in app.client.chain],
        "org": app.client.organization,
        "project": app.client.project,
        "steps": app.cfg.max_steps,
    }
    process = subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**new_child_env(), "ASCLII_HOME": str(app.store.home)},
        cwd=session.cwd,
        start_new_session=os.name != "nt",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        text=True,
        encoding="utf-8",
    )
    ui = app.ui
    error = ""
    detached = False
    try:
        process.stdin.write(json_string(options) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            event = json.loads(line)
            kind = event["type"]
            text = event.get("text", "")
            if kind == "continu_started" and detach:
                detached = True
                break
            if kind == "confirm":
                process.stdin.write("yes\n" if ui.confirm(text) else "no\n")
                process.stdin.flush()
            elif kind == "error":
                error = text
            elif kind == "working":
                if event.get("last_usage"):
                    session.last_usage = event["last_usage"]
                ui.busy(text, phase="think")
            elif kind in ("warning", "info", "progress", "tool", "tool_result", "diff"):
                ui.stop_busy()
                {
                    "warning": ui.warn,
                    "info": ui.info,
                    "progress": ui.interim,
                    "tool": ui.action,
                    "tool_result": ui.tool_result,
                    "diff": ui.patch,
                }[kind](text)
            elif kind == "vercel_route":
                ui.emit(kind, **{k: v for k, v in event.items() if k != "type"})
    except KeyboardInterrupt:
        detached = True
    finally:
        process.stdout.close()
        process.stdin.close()
        ui.stop_busy()
        if detached:
            threading.Thread(target=process.wait, daemon=True).start()
    if detached:
        ui.info(f"Travail sur le PC · asclii --resume {session.short} /continu status")
        return ""
    code = process.wait()
    latest = app.store.get(session.id)
    vars(session).update(vars(latest))
    if code or session.pending:
        raise Problem(error or "Processus continu arrêté. Consulte /continu status puis /continue.")
    ui.responding()
    ui.answer(session.last)
    return session.last
