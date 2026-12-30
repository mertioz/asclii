"""Terminal mobile. Le client ne dialogue qu’avec App, sur une liaison déjà authentifiée."""

from __future__ import annotations

import json
import secrets
import socket
import struct
import threading
import time
from pathlib import Path

from . import __version__
from .application import App
from .common import Problem, clip, short_path
from .state import Session, Store, data_home
from .ui import UI


class Channel:
    def __init__(self, stream):
        self.sock = stream
        self.lock = threading.Lock()
        self.offline = False

    def send(self, event_type, **data):
        packet = json.dumps({"type": event_type, **data}, ensure_ascii=False).encode()
        if len(packet) > 4_000_000:
            raise Problem("Sortie trop grande. Précise le filtre ou utilise /timeline.")
        with self.lock:
            if not self.offline:
                try:
                    self.sock.sendall(struct.pack("!I", len(packet)) + packet)
                    return
                except OSError:
                    self.offline = True
            # Laisser le moteur enregistrer une réponse déjà facturée, mais ne
            # jamais accepter une confirmation ou un autre appel sans le client.
            if event_type not in {"line", "delta", "preview", "table"}:
                raise EOFError

    def read(self, size):
        data = bytearray()
        while len(data) < size:
            part = self.sock.recv(size - len(data))
            if not part:
                raise EOFError
            data.extend(part)
        return data

    def recv(self):
        size = struct.unpack("!I", self.read(4))[0]
        if not 0 < size <= 1_000_000:
            raise EOFError
        packet = json.loads(self.read(size))
        if not isinstance(packet, dict):
            raise EOFError
        return packet


class MobileUI(UI):
    def __init__(self, cfg, channel):
        self.link = channel
        self.last_delta = 0
        self.partial = ""
        super().__init__(cfg, json_mode=True, plain=True, interactive=True)

    def begin_screen(self, host):
        pass

    def emit(self, event, **fields):
        if event == "delta":
            self.partial += fields["text"]
            now = time.monotonic()
            if now - self.last_delta < 0.09:
                return
            self.last_delta = now
            self.link.send("delta", text=self.partial)
            self.partial = ""
        elif event == "working":
            self.partial = ""
            session = self.host.s
            self.link.send("working", text=fields["text"], id=session.id if session.revision else "")
        elif "rows" in fields:
            self.link.send("table", headers=fields["headers"], rows=fields["rows"])
        elif "text" in fields:
            self.link.send("line", kind=event, text=clip(self.clean(fields["text"]), 250000))

    def set_busy(self, text):
        self.link.send("working", text=self.clean(text))

    def preview(self, text):
        self.link.send("preview", text=self.clean(text[-1400:]))

    def prompt(self, mode, title, **fields):
        nonce = secrets.token_hex(12)
        self.link.send("prompt", mode=mode, title=self.clean(title), nonce=nonce, **fields)
        previous = self.link.sock.gettimeout()
        self.link.sock.settimeout(180)
        try:
            while True:
                answer = self.link.recv()
                if answer.get("type") == "sync":
                    continue
                if answer.get("type") != "reply" or answer.get("nonce") != nonce:
                    raise Problem("Réponse périmée. Action annulée.")
                value = answer.get("value")
                return value if isinstance(value, str) else ""
        finally:
            self.link.sock.settimeout(previous)

    def confirm(self, text):
        return self.prompt("confirm", text) == "yes"

    def ask(self, label, *, secret=False, default=""):
        return self.prompt(
            "secret" if secret else "input", label, initial="" if secret else default
        ).strip()

    def pick(self, title, rows, *, selected="", search=""):
        rows = list(rows)
        if not rows:
            self.info("Aucune option disponible.")
            return None
        values = [[self.clean(k), self.clean(v)] for k, v, *_ in rows]
        reply = self.prompt("pick", title, items=values, selected=self.clean(selected), search=search)
        if not reply.isdecimal() or len(reply) > 7 or int(reply) >= len(rows):
            return None
        return rows[int(reply)][0]


def state(app):
    s = app.s
    p = app.ui.palette
    return {
        "model": s.model,
        "agent": s.agent,
        "provider": app.client.name,
        "connected": bool(app.client.key),
        "permission": app.permission,
        "cwd": short_path(s.cwd),
        "folder": s.root.name or "/",
        "name": app.ui.clean(s.name),
        "id": s.id if s.revision else "",
        "pending": bool(s.pending),
        "revision": s.revision,
        "ramp": list(p.ramp),
        "accent": p.accent2,
        "background": p.bg,
        "motion": app.cfg.motion,
        "motif": app.cfg.motifs.get("home", "fleur"),
        "draft": app.draft,
    }


def history(app, before=None):
    s = app.s
    end = len(s.turns) if before is None else min(max(0, int(before)), len(s.turns))
    start = end
    items = []
    remaining = 400000
    for t in reversed(s.turns[:end]):
        user = clip(app.ui.clean(t["user"]), 120000)
        answer = clip(app.ui.clean(t["assistant"]), 250000)
        remaining -= len(user) + len(answer)
        if items and (remaining < 0 or len(items) >= 30):
            break
        items.append([user, answer, t.get("model", "")])
        start -= 1
    app.ui.link.send("history", items=items[::-1], before=start, older=before is not None)


def sync(app):
    """Actualiser les tours enregistrés sur le PC sans écrire dans une session concurrente."""
    if not app.s.revision:
        return
    with app.store.db() as db:
        row = db.execute("SELECT rev FROM chat WHERE id=?", (app.s.id,)).fetchone()
    if not row:
        app.switch_session(app.new())
        app.ui.warn("Discussion supprimée sur le PC.")
    elif row[0] != app.s.revision:
        app.switch_session(app.store.get(app.s.id))
    else:
        return
    history(app)
    app.ui.link.send("state", **state(app))


def serve(stream, transport, *, home=None, root=None):
    link = Channel(stream)
    store = Store(home or data_home())
    cfg = store.config
    ui = MobileUI(cfg, link)
    app = App(
        store,
        ui,
        Session(str(root or Path.cwd()), cfg.model, cfg.effort),
        permission="read" if cfg.read_only else "ask",
    )
    app.in_loop = True
    try:
        commands = [[c.name, c.help, c.usage, list(c.aliases)] for c in app.registry.commands.values()]
        link.send(
            "hello",
            version=__version__,
            pc=socket.gethostname(),
            transport=transport,
            commands=commands,
            **state(app),
        )
        while app.running:
            request = link.recv()
            op = request.get("type")
            if op == "sync":
                try:
                    sync(app)
                    link.send("pong")
                except Problem as exc:
                    ui.warn(str(exc))
                continue
            if op == "bye":
                return
            try:
                if op == "older":
                    history(app, request["before"])
                    continue
                if op != "run" or not isinstance(request.get("text"), str):
                    raise Problem("Requête inconnue.")
                text = request["text"].strip()
                if not text:
                    continue
                old = app.s
                previous_turns = len(old.turns)
                if old.revision:
                    sync(app)
                    if old is not app.s and not text.startswith(("/resume ", "/new", "/sessions")):
                        raise Problem("Le fil a changé sur le PC. Vérifie-le avant de renvoyer ta demande.")
                if text in (
                    "/veille",
                    "/idle",
                    "/screensaver",
                    "/demo",
                    "/animations demo",
                    "/animations veille",
                ):
                    link.send("demo")
                    continue
                if text in ("/animations", "/motion", "/animation"):
                    from .motion import OBJECTS, PHASES

                    phase = ui.pick("Phase", list(PHASES.items()))
                    if phase:
                        name = ui.pick("Animation", [("auto", "Par défaut"), *OBJECTS.items()])
                        if name:
                            app.execute(f"/animations {phase} {name}")
                    continue
                if (
                    text.split(maxsplit=1)[0].lower() in ("/connect", "/login", "/auth", "/key")
                    and "--stdin" in text.split()
                ):
                    raise Problem("Utilise le champ masqué de /connect sur le téléphone.")
                app.execute(text)
                if old is not app.s or len(app.s.turns) < previous_turns or text in ("/undo", "/redo"):
                    history(app)
            except (TimeoutError, EOFError, ConnectionError):
                raise
            except Exception as exc:
                ui.error(str(exc) or type(exc).__name__)
            finally:
                link.send("state", **state(app))
                app.draft = ""
                link.send("ready", closed=not app.running)
    finally:
        app.close()
