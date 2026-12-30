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
        self.keyring = sys.platform == "linux" and provider == "vercel"
        self.marker = home / (provider + ".keyring")
        self.override = None

    @property
    def can_save(self):
        return os.name == "nt" or self.keyring and os.access("/usr/bin/secret-tool", os.X_OK)

    def _secret(self, operation, value=""):
        args = ["/usr/bin/secret-tool", operation]
        if operation == "store":
            args.append("--label=ASCLII · Vercel AI Gateway")
        args.extend(
            [
                "application",
                "asclii",
                "provider",
                "vercel",
                "profile",
                fingerprint(os.fsencode(self.marker.resolve())),
            ]
        )
        try:
            result = subprocess.run(
                args, input=value.encode(), capture_output=True, timeout=45, env=new_child_env(), check=True
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise Problem("Trousseau Linux indisponible. Essaie /connect vercel session.") from exc
        return result.stdout.decode().strip()

    def get(self) -> str:
        if self.override is not None:
            return self.override
        key = os.getenv(self.env, "").strip()
        if not key and self.keyring and self.marker.is_file():
            return self._secret("lookup")
        if not key and self.path.is_file() and os.name == "nt":
            key = _dpapi(self.path.read_bytes(), True).decode()
        return key

    def source(self) -> str:
        if self.override is not None:
            return "connexion locale" if self.override else "déconnecté"
        if os.getenv(self.env, "").strip():
            return self.env
        if self.keyring and self.marker.is_file():
            return "trousseau Linux"
        return "coffre Windows" if os.name == "nt" and self.path.is_file() else "déconnecté"

    def save(self, key: str, temporary: bool = False):
        if not temporary and self.keyring:
            self._secret("store", key)
            atomic_write(self.marker, b"secret-service\n")
        elif not temporary:
            atomic_write(self.path, _dpapi(key.encode()))
        self.override = key

    def forget(self):
        if self.keyring and self.marker.is_file():
            self._secret("clear")
            self.marker.unlink()
        if os.name == "nt":
            self.path.unlink(missing_ok=True)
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
    read_only: bool = False
    timestamps: bool = False
    thinking: bool = False
    memory: bool = True
    search: bool = False
    caffeinate: bool = False
    optimization: str = "balanced"
    context_chars: int = 32000
    max_output_tokens: int = 0
    max_steps: int = 50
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
        if "optimization" not in data and result.context_chars == 110000:
            result.context_chars = 32000
        if result.optimization not in ("balanced", "eco"):
            raise Problem("Profil de contexte inconnu.")
        if not (
            (result.max_output_tokens == 0 or 256 <= result.max_output_tokens <= 128000)
            and 1 <= result.max_steps <= 1000
            and 5 <= result.shell_timeout <= 3600
            and 4000 <= result.context_chars <= 2000000
        ):
            raise Problem(f"Limites incorrectes dans {path}. Consulte le guide de configuration.")
        return result

    def temporary(self, name, value):
        if not hasattr(self, "_overrides"):
            self._overrides = {}
        self._overrides.setdefault(name, getattr(self, name))
        setattr(self, name, value)

    def pin(self, name):
        getattr(self, "_overrides", {}).pop(name, None)

    def save(self, home: Path):
        # Les options d'une exécution isolée ne doivent pas devenir permanentes
        # lors de l'enregistrement d'une autre préférence, par exemple /theme.
        write_json(home / "config.json", {**asdict(self), **getattr(self, "_overrides", {})})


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
            add_usage(self.usage_by_key.setdefault(key_id, {}), delta)
        self.last_usage = delta
        add_usage(self.usage, delta)

    def note_child(self, child: Session):
        self.child_usage[child.id] = dict(child.usage)

    def usage_total(self):
        from .meter import merged

        return merged(self.usage, self.child_usage)

    def fork(self, count: int | None = None) -> Session:
        s = Session(self.cwd, self.model, self.effort, self.agent, parent=self.id)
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
    def unpack(data: bytes) -> Session:
        raw = _dpapi(data[1:], True) if data.startswith(b"W") else data[1:]
        return Session(**json.loads(zlib.decompress(raw)))

    def save(self, s: Session):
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

    def memory_path(self, cwd: Path) -> Path:
        from .common import fingerprint

        return self.home / "memory" / (fingerprint(os.path.normcase(str(cwd)).encode())[:20] + ".json")
