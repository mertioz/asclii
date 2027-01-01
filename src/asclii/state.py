"""Réglages utilisateur, protection Windows et conversations versionnées."""

from __future__ import annotations

import ctypes
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import zlib
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .common import (
    ASTRA,
    Problem,
    atomic_write,
    fingerprint,
    json_string,
    load_json,
    new_child_env,
    timestamp,
    write_json,
)
from .permissions import MODES


def data_home() -> Path:
    return (
        Path(
            os.environ.get("ASCLII_HOME")
            or Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "asclii"
        )
        .expanduser()
        .resolve()
    )


def _dpapi(value: bytes, decrypt: bool = False) -> bytes:
    """CryptProtectData, portée utilisateur Windows. Aucun secret sur la ligne de commande."""
    if os.name != "nt":
        raise Problem("Le coffre DPAPI nécessite Windows. Utilise OPENAI_API_KEY pour cette session.")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(value)
    msg = Blob(len(value), ctypes.addressof(buf))
    out = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(Blob),
    ]
    if not fn(ctypes.byref(msg), None, None, None, None, 1, ctypes.byref(out)):
        raise Problem(f"Le coffre Windows a refusé l’opération ({ctypes.get_last_error()}).")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))


class Vault:
    def __init__(self, home: Path, provider="openai"):
        from .models import PROVIDERS

        if provider not in PROVIDERS:
            raise Problem("Fournisseur inconnu.")
        self.path = home / (provider + ".dpapi")
        self.env = "AI_GATEWAY_API_KEY" if provider == "vercel" else provider.upper() + "_API_KEY"
        self.provider = provider
        self.keyring = sys.platform == "linux"
        self.marker = home / (provider + ".keyring")
        self.override = None
        self._stored = None
        self._temporary = []
        self._order = []
        self._stamp = None

    @property
    def can_save(self):
        return os.name == "nt" or self.keyring and os.access("/usr/bin/secret-tool", os.X_OK)

    def _secret(self, operation, value=""):
        args = ["/usr/bin/secret-tool", operation]
        if operation == "store":
            args.append("--label=ASCLII · " + self.provider)
        args.extend(
            [
                "application",
                "asclii",
                "provider",
                self.provider,
                "profile",
                fingerprint(os.fsencode(self.marker.resolve())),
            ]
        )
        try:
            result = subprocess.run(
                args, input=value.encode(), capture_output=True, timeout=45, env=new_child_env(), check=True
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise Problem(
                f"Trousseau Linux indisponible. Essaie /connect {self.provider} session."
            ) from exc
        return result.stdout.decode().strip()

    def stamp(self):
        target = self.marker if self.keyring else self.path
        try:
            # Le marqueur ne contient aucun secret. Deux mises à jour successives
            # peuvent avoir le même horodatage sur un volume amovible.
            if self.keyring:
                return target.read_bytes()
            return fingerprint(target.read_bytes())
        except FileNotFoundError:
            return None

    def stored(self):
        stamp = self.stamp()
        if self._stored is None or self._stamp != stamp:
            raw = ""
            if self.keyring and stamp is not None:
                raw = self._secret("lookup")
            elif os.name == "nt" and stamp is not None:
                raw = _dpapi(self.path.read_bytes(), True).decode()
            # Les coffres créés avant 1.5 contiennent la clé seule.
            if raw.startswith("asclii:keys:1\n"):
                values = raw.splitlines()[1:]
            else:
                values = [raw] if raw else []
            if not all(
                value and value.isascii() and all(33 <= ord(c) <= 126 for c in value) for value in values
            ):
                raise Problem("Coffre de clés invalide.")
            self._stored = list(dict.fromkeys(values))
            self._stamp = stamp
            self._order = []
        return self._stored.copy()

    def keys(self):
        if self.override == "":
            return []
        values = self.stored()
        env = os.getenv(self.env, "").strip()
        ordered = dict.fromkeys(k for k in [*self._temporary, env, *values] if k)
        return list(dict.fromkeys([*(k for k in self._order if k in ordered), *ordered]))

    def get(self) -> str:
        return next(iter(self.keys()), "")

    def location(self, key):
        if key in self._temporary:
            return "session"
        if key == os.getenv(self.env, "").strip():
            return self.env
        return "trousseau Linux" if self.keyring else "coffre Windows"

    def has_overrides(self):
        return bool(self._temporary or os.getenv(self.env, "").strip())

    def source(self) -> str:
        if self.override == "":
            return "déconnecté"
        if self._temporary and self.get() in self._temporary:
            return "session"
        if os.getenv(self.env, "").strip() and self.get() == os.getenv(self.env).strip():
            return self.env
        if self.keyring and self.marker.is_file():
            return "trousseau Linux"
        return "coffre Windows" if os.name == "nt" and self.path.is_file() else "déconnecté"

    def _write(self, values):
        from .updates import _lock

        values = list(dict.fromkeys(values))
        with _lock(self.path.with_suffix(".vault.lock")):
            if self._stamp != self.stamp():
                raise Problem("Le coffre a changé dans un autre terminal. Relis /keys list.")
            if values:
                raw = values[0] if len(values) == 1 else "asclii:keys:1\n" + "\n".join(values)
                if self.keyring:
                    self._secret("store", raw)
                    atomic_write(self.marker, b"secret-service " + uuid.uuid4().hex.encode() + b"\n")
                else:
                    atomic_write(self.path, _dpapi(raw.encode()))
            elif self.keyring and self.marker.is_file():
                self._secret("clear")
                self.marker.unlink()
            elif os.name == "nt":
                self.path.unlink(missing_ok=True)
            self._stored = values
            self._stamp = self.stamp()

    def register_session(self, ordered):
        """Les identifiants fournis par un appelant restent limités à son processus."""
        existing = set(self.keys())
        self._temporary.extend(k for k in ordered if k not in existing)
        self.override = None
        self._order = list(dict.fromkeys(ordered))

    def save(self, key, temporary=False):
        if not key or not key.isascii() or any(not 33 <= ord(c) <= 126 for c in key):
            raise Problem("Clé invalide.")
        # Une reconnexion donne la priorité à cette clé sans perdre les anciennes.
        previous = self.keys()
        if temporary:
            self.register_session([key, *previous])
            return
        self._write([key, *self.stored()])
        self._temporary = [item for item in self._temporary if item != key]
        self.override = None
        self._order = list(dict.fromkeys([key, *previous]))

    def edit(self, ordered, *, temporary=False):
        """Conserver l’ordre sans écrire une clé d’environnement ou de session sur disque."""
        if self._stored is not None and self._stamp != self.stamp():
            raise Problem("Le coffre a changé dans un autre terminal. Relis /keys list.")
        old = self.stored()
        env = os.getenv(self.env, "").strip()
        present = self.keys()
        if len(set(ordered)) != len(ordered) or any(
            not k or not k.isascii() or any(not 33 <= ord(c) <= 126 for c in k) for k in ordered
        ):
            raise Problem("Clé invalide ou déjà enregistrée.")
        if env and env in present and env not in ordered:
            raise Problem(f"Retire {self.env} de ton environnement pour supprimer cette clé.")
        temp = [k for k in ordered if k in self._temporary or (temporary and k not in present)]
        persist = [k for k in ordered if k in old or (k != env and k not in temp)]
        if persist != old:
            self._write(persist)
        self._temporary = temp
        self.override = None
        self._order = list(ordered)

    def forget(self):
        self._stamp = self.stamp()
        self._write([])
        self._order = []
        self._temporary = []
        self.override = ""


@dataclass
class Settings:
    model: str = ASTRA
    auto_update: bool = True
    effort: str = "auto"
    theme: str = "carmin"
    palettes: dict = field(default_factory=dict)
    motion: str = "normal"
    motifs: dict = field(default_factory=dict)
    pet: str = "off"
    statusline: str = "agent model mode permissions tokens"
    title: str = "asclii · {project}"
    tui: str = "rich"
    vim: bool = False
    raw: bool = False
    privacy: bool = False
    permission: str = "ask"
    persistent: bool = False
    continuous: bool = False
    timestamps: bool = False
    thinking: bool = False
    memory: bool = True
    search: bool = False
    caffeinate: bool = False
    optimization: str = "balanced"
    context_chars: int = 32000
    max_output_tokens: int = 0
    max_steps: int = 0
    shell_timeout: int = 120
    organization: str = ""
    project: str = ""
    keymap: dict = field(
        default_factory=lambda: {
            "model": "c-g",
            "new": "c-n",
            "sessions": "c-r",
            "copy": "c-o",
            "agent": "c-t",
        }
    )
    presets: dict = field(default_factory=dict)
    hooks: dict = field(default_factory=dict)
    mcp: dict = field(default_factory=dict)
    enabled_plugins: list = field(default_factory=list)
    recent_models: list = field(default_factory=list)

    @property
    def read_only(self):
        return self.permission == "read"

    @property
    def selection(self):
        return self.model, self.effort, self.persistent

    @classmethod
    def load(cls, home: Path) -> Settings:
        path = home / "config.json"
        data = load_json(path, {})
        if not isinstance(data, dict):
            raise Problem(f"Réglages invalides dans {path}.")
        result = cls()
        for item in fields(cls):
            if item.name in data:
                value = data[item.name]
                if type(value) is not type(getattr(result, item.name)):
                    raise Problem(f"Valeur incorrecte pour {item.name} dans {path}.")
                setattr(result, item.name, value)
        if "permission" not in data and data.get("read_only") is True:
            result.permission = "read"
        if result.permission not in MODES:
            raise Problem("Autorisation invalide dans les réglages ASCLII.")
        if result.continuous:
            from .continuous import require

            require(result.model)
        if result.persistent:
            from .models import is_astra

            if not is_astra(result.model):
                raise Problem("Le réglage Persistent nécessite un modèle Astra compatible.")
        if "optimization" not in data and result.context_chars == 110000:
            result.context_chars = 32000
        # Jusqu'à 1.9.0, chaque enregistrement écrivait 50 même sans choix de l'utilisateur.
        if result.max_steps == 50 and not data.get("max_steps_explicit"):
            result.max_steps = 0
        if result.optimization not in ("balanced", "eco"):
            raise Problem("Profil de contexte inconnu.")
        if not (
            (result.max_output_tokens == 0 or 256 <= result.max_output_tokens <= 128000)
            and 0 <= result.max_steps <= 1000
            and 5 <= result.shell_timeout <= 3600
            and 4000 <= result.context_chars <= 2000000
        ):
            raise Problem(f"Limites incorrectes dans {path}. Consulte le guide de configuration.")
        result._baseline = asdict(result)
        return result

    def temporary(self, name, value):
        if not hasattr(self, "_overrides"):
            self._overrides = {}
        self._overrides.setdefault(name, getattr(self, name))
        setattr(self, name, value)

    def pin(self, name):
        getattr(self, "_overrides", {}).pop(name, None)

    def refresh_shared(self, home):
        """Les menus du PC et du mobile partagent le même profil, même sur deux fils différents."""
        current = Settings.load(home)
        if not hasattr(self, "_baseline"):
            self._baseline = asdict(self)
        changed = False
        for key in (
            "permission",
            "model",
            "effort",
            "persistent",
            "continuous",
            "thinking",
            "motion",
            "motifs",
            "recent_models",
        ):
            value = getattr(current, key)
            if value != getattr(self, key):
                changed = True
                setattr(self, key, value)
                self._baseline[key] = current._baseline[key]
        return changed

    def save(self, home: Path, *, force=()):
        # Éviter qu’un changement de thème depuis une autre fenêtre rétablisse
        # une ancienne permission ou sépare l’effort du modèle qui lui correspond.
        from .updates import _lock

        values = {**asdict(self), **getattr(self, "_overrides", {})}
        baseline = getattr(self, "_baseline", {})
        dirty = set(force) | {k for k, v in values.items() if v != baseline.get(k)}
        selection = {"model", "effort", "persistent", "continuous"}
        if dirty & selection:
            dirty.update(selection)
        home.mkdir(parents=True, exist_ok=True)
        with _lock(home / "config.lock"):
            saved = asdict(Settings.load(home))
            saved.update({k: values[k] for k in dirty})
            if saved["max_steps"] == 0:
                # Un terminal 1.9.0 encore ouvert rejette un zéro explicite.
                del saved["max_steps"]
            elif saved["max_steps"] == 50:
                saved["max_steps_explicit"] = True
            write_json(home / "config.json", saved)
        self._baseline = values


@dataclass
class Session:
    cwd: str
    model: str = ASTRA
    effort: str = "auto"
    agent: str = "code"
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = "Nouvelle session"
    created: str = field(default_factory=timestamp)
    updated: str = field(default_factory=timestamp)
    revision: int = 0
    archived: bool = False
    parent: str = ""
    turns: list[dict] = field(default_factory=list)
    undone: list[dict] = field(default_factory=list)
    summary: str = ""
    summary_ai: bool = False
    compacted: int = 0
    goal: str = ""
    goal_status: str = ""
    pending: dict = field(default_factory=dict)
    persistent: bool = False
    continuous: bool = False
    fast: bool = False
    remote: bool = False
    daybreak: str = ""
    usage: dict = field(
        default_factory=lambda: {"input": 0, "cached": 0, "output": 0, "reasoning": 0, "requests": 0}
    )
    share: dict = field(default_factory=dict)
    checkpoints: dict = field(default_factory=dict)
    child_usage: dict = field(default_factory=dict)
    caps: dict = field(default_factory=dict)
    last_usage: dict = field(default_factory=dict)
    usage_by_key: dict = field(default_factory=dict)
    last_key_id: str = ""
    savings: dict = field(default_factory=dict)
    completion_window: str = "soonest"
    progress: str = ""

    @property
    def root(self):
        return Path(self.cwd)

    @property
    def short(self):
        return self.id[:8]

    @property
    def last(self) -> str:
        return self.turns[-1].get("assistant", "") if self.turns else ""

    def account(
        self,
        usage: dict | None,
        *,
        model=None,
        tier="default",
        window="soonest",
        tools=None,
        at=None,
        key_id="",
        reported_cost=None,
    ):
        from .meter import add_usage, measure

        delta = measure(usage, model or self.model, tier=tier, window=window, tools=tools, at=at)
        if reported_cost is not None:
            delta.update(nanousd=reported_cost, unpriced=0, reported_prices=1)
        if key_id:
            self.last_key_id = key_id
            add_usage(self.usage_by_key.setdefault(key_id, {}), delta)
        # Ce libellé reste dans le relevé individuel, jamais dans les totaux additionnés.
        self.last_usage = {**delta, "context_model": self.pending.get("model", model or self.model)}
        add_usage(self.usage, delta)

    def note_child(self, child: Session):
        self.child_usage[child.id] = child.usage_total()

    def usage_total(self):
        from .meter import merged

        return merged(self.usage, self.child_usage)

    def fork(self, count: int | None = None) -> Session:
        s = Session(self.cwd, self.model, self.effort, self.agent, parent=self.id)
        s.continuous = self.continuous
        s.turns = [{**t, "changes": []} for t in self.turns[:count]]
        s.name = "Branche · " + self.name[:60]
        if self.compacted <= len(s.turns):
            s.summary, s.compacted = self.summary, self.compacted
            s.summary_ai = self.summary_ai
        return s

    def messages(self, budget: int) -> list[dict]:
        from .efficiency import history_window

        return history_window(self, budget).messages


class Store:
    """Une écriture concurrente ne doit jamais écraser une conversation plus récente."""

    def __init__(self, home: Path):
        self.home = home
        home.mkdir(parents=True, exist_ok=True)
        self.path = home / "sessions.sqlite3"
        self.vault = Vault(home)
        self.vaults = {
            "openai": self.vault,
            "deepseek": Vault(home, "deepseek"),
            "vercel": Vault(home, "vercel"),
        }
        self.config = Settings.load(home)
        self._active = threading.local()
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS chat(
                id TEXT PRIMARY KEY, rev INTEGER NOT NULL, cwd TEXT NOT NULL,
                updated INTEGER NOT NULL, archived INTEGER NOT NULL, data BLOB NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS by_cwd ON chat(cwd, archived, updated DESC)")
            db.execute("""CREATE TABLE IF NOT EXISTS guidance(
                token TEXT PRIMARY KEY, session TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
                data BLOB)""")

    @contextmanager
    def connection(self):
        """Une connexion par fil de travail. Aucune transaction ouverte durant l'attente de l'API."""
        current = getattr(self._active, "db", None)
        if current is not None:
            yield current
            return
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute("PRAGMA secure_delete=ON")
            self._active.db = db
            try:
                yield db
            finally:
                self._active.db = None

    @contextmanager
    def db(self):
        with self.connection() as db, db:
            yield db

    def usage_index(self, cwd=None):
        """Limiter la mémoire de /usage all à une transcription déchiffrée à la fois."""
        counters = {}
        pending = 0
        query = "SELECT data FROM chat" + (" WHERE cwd=?" if cwd is not None else "")
        with self.db() as db:
            for row in db.execute(query, (os.path.normcase(str(cwd)),) if cwd is not None else ()):
                session = self.unpack(row[0])
                counters[session.id] = session.usage
                pending += bool(session.pending)
        return counters, pending

    def key_usage_index(self):
        """Les sous-agents ont leur propre ligne. Les anciens totaux restent sans attribution."""
        from .meter import add_usage
        from .models import provider_for

        totals, legacy = {}, {}
        with self.db() as db:
            for (blob,) in db.execute("SELECT data FROM chat"):
                session = self.unpack(blob)
                remaining = {k: session.usage.get(k, 0) for k in ("requests", "input", "output")}
                for key_id, counters in session.usage_by_key.items():
                    add_usage(totals.setdefault(key_id, {}), counters)
                    for name in remaining:
                        remaining[name] -= counters.get(name, 0)
                if remaining["requests"] > 0:
                    bucket = legacy.setdefault(provider_for(session.model), {})
                    for name, count in remaining.items():
                        bucket[name] = bucket.get(name, 0) + count
        return totals, legacy

    @staticmethod
    def pack(data: dict) -> bytes:
        raw = zlib.compress(json_string(data).encode(), 3)
        return b"W" + _dpapi(raw) if os.name == "nt" else b"Z" + raw

    @staticmethod
    def _decode(data: bytes) -> dict:
        raw = _dpapi(data[1:], True) if data.startswith(b"W") else data[1:]
        return json.loads(zlib.decompress(raw))

    @staticmethod
    def unpack(data: bytes) -> Session:
        return Session(**Store._decode(data))

    def submit_guidance(self, token: str, text: str) -> bool:
        """Le terminal écrit sans modifier la révision du moteur ou de son processus continu."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM guidance WHERE token=?", (token,)).fetchone()
            if not row:
                return False
            messages = self._decode(row[0])["messages"] if row[0] else []
            messages.append(text)
            db.execute(
                "UPDATE guidance SET count=count+1, data=? WHERE token=?",
                (self.pack({"messages": messages}), token),
            )
            return True

    def guidance_waiting(self, pending):
        if not pending.get("inbox"):
            return False
        with self.db() as db:
            return (
                db.execute(
                    "SELECT 1 FROM guidance WHERE token=? AND count>?",
                    (pending["inbox"], pending.get("received", 0)),
                ).fetchone()
                is not None
            )

    def guidance(self, pending):
        if not pending.get("inbox"):
            return []
        seen = pending.get("received", 0)
        with self.db() as db:
            row = db.execute(
                "SELECT data FROM guidance WHERE token=? AND count>?", (pending["inbox"], seen)
            ).fetchone()
        return self._decode(row[0])["messages"][seen:] if row else []

    def close_guidance(self, pending):
        """Une entrée au dernier instant doit soit prolonger le tour, soit rester dans le champ."""
        if not pending.get("inbox"):
            return True
        with self.db() as db:
            # La ligne peut déjà être fermée si le PC s’est arrêté juste avant la sauvegarde finale.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT count FROM guidance WHERE token=?", (pending["inbox"],)).fetchone()
            if row and row[0] > pending.get("received", 0):
                return False
            db.execute("DELETE FROM guidance WHERE token=?", (pending["inbox"],))
            return True

    def save(self, s: Session):
        if s.pending.get("continu"):
            from .continuous import write_access

            with write_access(self.home, s.pending["continu"]):
                return self._save(s)
        self._save(s)

    def _save(self, s: Session):
        s.updated = timestamp()
        new = s.revision + 1
        packed = self.pack({**vars(s), "revision": new})
        vals = (new, os.path.normcase(s.cwd), time.time_ns(), int(s.archived), packed, s.id)
        with self.db() as db:
            if not s.revision:
                db.execute("INSERT INTO chat(rev,cwd,updated,archived,data,id) VALUES (?,?,?,?,?,?)", vals)
            else:
                result = db.execute(
                    "UPDATE chat SET rev=?,cwd=?,updated=?,archived=?,data=? WHERE id=? AND rev=?",
                    (*vals, s.revision),
                )
                if not result.rowcount:
                    raise Problem("Session modifiée dans un autre terminal. Reprends-la avec /resume.")
            if token := s.pending.get("inbox"):
                db.execute("INSERT OR IGNORE INTO guidance(token,session) VALUES(?,?)", (token, s.id))
            elif not s.pending:
                db.execute("DELETE FROM guidance WHERE session=?", (s.id,))
        s.revision = new

    def recent(
        self, cwd: Path | None = None, archived: bool | None = False, limit: int = 40
    ) -> list[Session]:
        query = "SELECT data FROM chat WHERE 1=1"
        args: list[Any] = []
        if cwd is not None:
            query += " AND cwd=?"
            args.append(os.path.normcase(str(cwd)))
        if archived is not None:
            query += " AND archived=?"
            args.append(int(archived))
        with self.db() as db:
            rows = db.execute(query + " ORDER BY updated DESC LIMIT ?", [*args, limit])
            return [self.unpack(row[0]) for row in rows]

    def get(self, key: str, cwd: Path | None = None) -> Session:
        key = key.strip()
        if key in ("", "last", "--last"):
            rows = self.recent(cwd, limit=1)
        else:
            with self.db() as db:
                rows = [
                    self.unpack(row[0])
                    for row in db.execute(
                        "SELECT data FROM chat WHERE substr(id,1,?)=? LIMIT 2", (len(key), key)
                    )
                ]
            if not rows:
                rows = [
                    s for s in self.recent(archived=None, limit=-1) if s.name.casefold() == key.casefold()
                ]
        if not rows:
            raise Problem("Aucune session correspondante. Consulte /sessions all.")
        if len(rows) > 1:
            raise Problem("Plusieurs sessions correspondent. Donne un identifiant plus long.")
        return rows[0]

    def delete(self, s: Session):
        with self.db() as db:
            if (
                s.revision
                and db.execute("DELETE FROM chat WHERE id=? AND rev=?", (s.id, s.revision)).rowcount == 0
            ):
                raise Problem("La session a changé. Recharge-la avant suppression.")
            db.execute("DELETE FROM guidance WHERE session=?", (s.id,))

    def memory_path(self, cwd: Path) -> Path:
        from .common import fingerprint

        return self.home / "memory" / (fingerprint(os.path.normcase(str(cwd)).encode())[:20] + ".json")
