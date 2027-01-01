"""Terminal mobile. Le client ne dialogue qu’avec App, sur une liaison déjà authentifiée."""

from __future__ import annotations

import base64
import json
import queue
import secrets
import select
import socket
import struct
import threading
import time
from pathlib import Path

from . import __version__
from . import continuous as cont
from .application import App
from .common import Problem, clip, short_path
from .models import is_astra, provider_for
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

    def busy(self, label, *, phase="tool"):
        self.emit("working", text=self.clean(label), phase=phase)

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
            self.link.send(
                "working",
                text=fields["text"],
                phase=fields.get("phase", "tool"),
                task=session.pending.get("continu", {}).get("id", ""),
                id=session.id if session.revision else "",
                deadline=session.pending.get("deadline", "") if session.pending.get("continu") else "",
            )
        elif "rows" in fields:
            self.link.send("table", headers=fields["headers"], rows=fields["rows"])
        elif "text" in fields:
            self.link.send("line", kind=event, text=clip(self.clean(fields["text"]), 250000))

    def set_busy(self, text):
        self.link.send("working", text=self.clean(text))

    def preview(self, text):
        self.link.send("preview", text=self.clean(text[-1400:]))

    def prompt(self, mode, title, **fields):
        return self.link.prompt(mode, self.clean(title), **fields)

    def confirm(self, text):
        return self.prompt("confirm", text) == "yes"

    def ask(self, label, *, secret=False, default=""):
        value = self.prompt("secret" if secret else "input", label, initial="" if secret else default)
        return value if secret else value.strip()

    def offer_archive(self, path, archive):
        # Laisser de la place à l’encodage base64 dans une trame de 4 Mo.
        if len(archive) > 2_900_000:
            self.warn("Archive trop grande pour le transfert mobile. Elle reste sur le PC.")
            return
        destination = self.pick(
            "Archive chiffrée enregistrée sur le PC",
            [
                ("pc", "Conserver uniquement sur le PC"),
                ("android", "Enregistrer aussi dans Téléchargements sur ce téléphone"),
            ],
            selected="pc",
        )
        if destination == "android":
            self.link.send("key_archive", name=path.name, payload=base64.b64encode(archive).decode("ascii"))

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
        "effort": "continu"
        if s.continuous or s.pending.get("continu")
        else "persistent"
        if s.persistent
        else s.effort,
        "continu": bool(s.continuous or s.pending.get("continu")),
        "native_persistent": is_astra(s.model),
        "continu_eligible": cont.supported(s.model),
        "continu_task": bool(s.pending.get("continu")),
        "task": s.pending.get("continu", {}).get("id", ""),
        "deadline": s.pending.get("deadline", "") if s.pending.get("continu") else "",
        "provider": app.client.name,
        "connected": bool(app.client.key),
        "permission": app.permission,
        "reasoning_summary": app.cfg.thinking,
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
        "motifs": dict(app.cfg.motifs),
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


def align(app, *, switch=False):
    """Le profil commun s’applique au prochain tour, jamais à un envoi déjà préparé."""
    s, cfg = app.s, app.cfg
    if s.pending:
        return False
    if provider_for(cfg.model) != app.client.provider:
        if not switch:
            return False
        app.switch_session(
            Session(
                s.cwd, cfg.model, cfg.effort, s.agent, persistent=cfg.persistent, continuous=cfg.continuous
            )
        )
        return True
    if (s.model, s.effort, s.persistent) == cfg.selection and s.continuous == cfg.continuous:
        return False
    if s.model != cfg.model:
        s.fast = s.remote = False
        s.daybreak = ""
        s.completion_window = "soonest"
    s.model, s.effort, s.persistent = cfg.selection
    s.continuous = cfg.continuous
    return True


def sync(app):
    """Relire les préférences et la révision du fil, sans réécrire la conversation."""
    previous = app.cfg.selection
    changed = app.cfg.refresh_shared(app.store.home)
    app.refresh_permission()
    replaced = False
    if app.s.revision:
        with app.store.db() as db:
            row = db.execute("SELECT rev FROM chat WHERE id=?", (app.s.id,)).fetchone()
        if not row:
            app.switch_session(app.new())
            app.ui.warn("Discussion supprimée sur le PC.")
            replaced = True
        elif row[0] != app.s.revision:
            app.switch_session(app.store.get(app.s.id))
            replaced = True
    old = app.s
    adjusted = align(app, switch=previous != app.cfg.selection)
    if replaced or app.s is not old:
        history(app)
    if replaced or adjusted or changed:
        app.ui.link.send("state", **state(app))
    return replaced or adjusted


def matches_view(app, request, text="", changed=False):
    """Refuser une commande composée sur un autre fil ou sous d’autres autorisations."""
    current = state(app)
    if any(request.get(k, current[k]) != current[k] for k in ("id", "task")):
        return False
    # Une tâche de fond écrit une révision à chaque étape. Le contrôle
    # reste valable si le téléphone vise toujours précisément cette tâche.
    if (
        current["task"]
        and request.get("task") == current["task"]
        and text.lower()
        in (
            "/cancel",
            "/continu status",
            "/continu pause",
        )
    ):
        return True
    return not changed and all(
        request.get(k, current[k]) == current[k] for k in ("revision", "permission", "model", "effort")
    )


class MobileHost:
    """Un seul travail côté PC. Une liaison TLS peut le rejoindre sans le relancer."""

    def __init__(self, *, home=None, root=None):
        self.home = home or data_home()
        self.root = root or Path.cwd()
        self.lock = threading.RLock()
        self.app = None
        self.busy = False
        self.messages = None
        self.wake = None
        self.question = None
        self.answer = queue.Queue(maxsize=1)
        self.last_id = ""

    def send(self, event_type, **data):
        with self.lock:
            if self.messages is not None:
                self.messages.put((event_type, data))
                try:
                    self.wake.send(b".")
                except BlockingIOError:
                    pass  # Une notification attend déjà dans le tube.

    def _show_prompt(self):
        self.question["nonce"] = secrets.token_hex(12)
        self.send("prompt", **self.question)

    def prompt(self, mode, title, **fields):
        with self.lock:
            self.answer = queue.Queue(maxsize=1)
            self.question = dict(mode=mode, title=title, **fields)
            self._show_prompt()
        try:
            try:
                reply = self.answer.get(timeout=180)
            except queue.Empty as exc:
                from .permissions import ApprovalExpired

                raise ApprovalExpired("Confirmation expirée. Aucune action autorisée.") from exc
            if reply is None:
                raise Problem("Réponse périmée. Action annulée.")
            return reply
        finally:
            with self.lock:
                self.question = None

    def _release(self):
        if self.app is not None:
            self.app.close()
            self.app = None

    def _open(self, transport):
        if self.app is None:
            store = Store(self.home)
            cfg = store.config
            self.app = App(
                store,
                MobileUI(cfg, self),
                Session(
                    str(self.root),
                    cfg.model,
                    cfg.effort,
                    persistent=cfg.persistent,
                    continuous=cfg.continuous,
                ),
            )
            self.app.in_loop = True
        app = self.app
        commands = [[c.name, c.help, c.usage, list(c.aliases)] for c in app.registry.commands.values()]
        self.send(
            "hello",
            version=__version__,
            pc=socket.gethostname(),
            transport=transport,
            commands=commands,
            busy=self.busy,
            recover=self.last_id,
            **state(app),
        )
        self.last_id = ""
        if self.busy:
            history(app)
            if app.s.pending.get("user"):
                app.ui.emit("user", text=app.s.pending["user"])
            if self.question and self.answer.empty():
                self._show_prompt()

    def attach(self, stream, transport):
        """Le fil réseau est seul propriétaire du socket, y compris pendant une génération."""
        channel = Channel(stream)
        signal, wake = socket.socketpair()
        with signal, wake:
            wake.setblocking(False)
            messages = queue.SimpleQueue()
            with self.lock:
                self.messages, self.wake = messages, wake
            try:
                with self.lock:
                    self._open(transport)
                while True:
                    while not messages.empty():
                        event, data = messages.get()
                        channel.send(event, **data)
                    pending = getattr(stream, "pending", lambda: 0)()
                    ready = [stream] if pending else select.select([stream, signal], [], [], 100)[0]
                    if not ready:
                        if self.busy:
                            continue
                        return
                    if signal in ready:
                        signal.recv(8192)
                    if stream in ready:
                        request = channel.recv()
                        if request.get("type") == "bye":
                            return
                        self.handle(request)
            finally:
                with self.lock:
                    self.messages = self.wake = None
                    if not self.busy:
                        self._release()

    def handle(self, request):
        with self.lock:
            op = request.get("type")
            if op == "reply":
                if self.question and self.answer.empty():
                    value = request.get("value")
                    valid = request.get("nonce") == self.question["nonce"] and isinstance(value, str)
                    self.answer.put_nowait(value if valid else None)
                return
            if op == "sync":
                if not self.busy:
                    try:
                        sync(self.app)
                    except (Problem, OSError) as exc:
                        self.app.ui.warn(str(exc))
                self.send("pong")
                return
            if op == "control":
                pending = self.app.s.pending
                job = pending.get("continu")
                if (
                    job
                    and request.get("id") == self.app.s.id
                    and request.get("task", job["id"]) == job["id"]
                ):
                    action = request.get("action")
                    if action == "status":
                        self.app.ui.info(cont.describe(pending))
                    elif action in ("pause", "cancel") and cont.running(self.home, job):
                        cont.signal(self.home, job, action)
                        self.app.ui.info("Pause demandée." if action == "pause" else "Annulation demandée.")
                return
            if self.busy:
                self.app.ui.warn("Une tâche est déjà en cours sur le PC.")
                return
            self.busy = True
            threading.Thread(
                target=self._execute, args=(request,), daemon=True, name="asclii-mobile-task"
            ).start()

    def _execute(self, request):
        app = self.app
        ui = app.ui
        link = self
        try:
            op = request.get("type")
            if op == "reopen":
                sid = request.get("id", "")
                if not isinstance(sid, str) or len(sid) != 32 or not sid.isalnum():
                    raise Problem("Identifiant de discussion invalide.")
                session = app.store.get(sid)
                if session.archived or (
                    not session.pending and provider_for(session.model) != app.client.provider
                ):
                    ui.info("Le fil précédent reste accessible dans /sessions.")
                    return
                app.switch_session(session)
                align(app)
                history(app)
                return
            if op == "older":
                if not sync(app) and matches_view(app, request):
                    history(app, request["before"])
                return
            if op != "run" or not isinstance(request.get("text"), str):
                raise Problem("Requête inconnue.")
            text = request["text"].strip()
            if not text:
                return
            old = app.s
            previous_turns = len(old.turns)
            changed = sync(app)
            if not matches_view(app, request, text, changed):
                # Le brouillon reste sur le téléphone. Aucun renvoi automatique.
                link.send("rejected")
                raise Problem(
                    "Le fil ou les réglages ont changé sur le PC. Vérifie-les avant de renvoyer ta demande."
                )
            if text in (
                "/veille",
                "/demo",
                "/animations demo",
                "/animations veille",
            ):
                link.send("demo")
                return
            if text in ("/animations",):
                from .motion import OBJECTS, PHASES

                phase = ui.pick("Phase", list(PHASES.items()))
                if phase:
                    name = ui.pick("Animation", [("auto", "Par défaut"), *OBJECTS.items()])
                    if name:
                        app.execute(f"/animations {phase} {name}")
                return
            if text.split(maxsplit=1)[0].lower() in ("/connect",) and "--stdin" in text.split():
                raise Problem("Utilise le champ masqué de /connect sur le téléphone.")
            app.execute(text)
            if app.s is not old:
                align(app)
            if old is not app.s or len(app.s.turns) < previous_turns or text in ("/undo", "/redo"):
                history(app)
        except Exception as exc:
            ui.error(str(exc) or type(exc).__name__)
        finally:
            with self.lock:
                self.busy = False
                if self.messages is None:
                    self.last_id = app.s.id if app.s.revision else ""
                    self._release()
                else:
                    self.send("state", **state(app))
                    app.draft = ""
                    self.send("ready", closed=not app.running)


def serve(stream, transport, *, home=None, root=None):
    MobileHost(home=home, root=root).attach(stream, transport)
