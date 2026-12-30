"""Primitives partagées. Les entrées du modèle et du terminal restent du texte."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

APP = "asclii"
ASTRA = "gpt-6.3-astra"
SECRETS = re.compile(
    r"(?i)\b(?:vck_[a-z0-9_-]{10,}|sk-(?:proj-|svcacct-|admin-)?[a-z0-9_\-]{14,}|"
    r"gh[pousr]_[a-z0-9_]{24,}|github_pat_[a-z0-9_]{24,}|AIza[a-z0-9_-]{30,}|"
    r"AKIA[A-Z0-9]{16})\b"
)
SECRET_ASSIGN = re.compile(
    r"""(?im)(\b(?:[a-z0-9_]*(?:api_key|access_token|secret_key|password|private_key)|authorization)\b["']?\s*[:=]\s*["']?(?:bearer\s+)?)([^\s"',}]{8,})"""
)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
USER_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\Z")


class Problem(Exception):
    """Incident à afficher sans trace technique ni données confidentielles."""


class Cancelled(Problem):
    pass


def redact(value: str, secret: str = "") -> str:
    if secret and len(secret) >= 6:
        value = value.replace(secret, "[clé masquée]")
    return SECRET_ASSIGN.sub(r"\1[masqué]", SECRETS.sub("[clé masquée]", value))


def safe_text(value: Any) -> str:
    return CONTROL.sub("", str(value).replace("\r\n", "\n").replace("\r", " "))


def clip(text: str, limit: int = 16000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n… [{len(text) - limit} caractères omis]"


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def short_path(path: Path | str) -> str:
    try:
        return "~" + os.sep + str(Path(path).relative_to(Path.home()))
    except ValueError:
        return str(path)


def json_string(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def identifier(text: str) -> str:
    if not USER_IDENTIFIER.fullmatch(text):
        raise Problem("Nom invalide. Utilise des lettres, des chiffres, un point, _ ou -.")
    return text


def atomic_write(path: Path, data: bytes, *, exclusive: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".asclii-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())
        if exclusive:
            try:
                os.link(tmp, path)
            except OSError as exc:
                if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.ENOSYS):
                    raise
                # exFAT ne gère pas les liens physiques. O_EXCL empêche tout écrasement.
                out = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(out, "wb") as target:
                    target.write(data)
                    target.flush()
                    os.fsync(target.fileno())
        else:
            if path.is_file():
                os.chmod(tmp, path.stat().st_mode & 0o777)
            os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write_json(path: Path, data: Any) -> None:
    atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def load_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return fallback
    except (UnicodeError, json.JSONDecodeError) as err:
        raise Problem(f"JSON illisible dans {path}. {err}") from err


def switch(value: str, current: bool) -> bool:
    key = value.strip().lower()
    if key in ("", "toggle"):
        return not current
    if key in ("on", "oui", "1", "true", "yes", "actif", "activate", "enable"):
        return True
    if key in ("off", "non", "0", "false", "no", "inactif", "disable"):
        return False
    raise Problem("Choisis on ou off.")


def split_first(text: str) -> tuple[str, str]:
    head, _, tail = text.strip().partition(" ")
    return head.lower(), tail.strip()


def unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        return text[1:-1]
    return text


def new_child_env() -> dict[str, str]:
    return {
        k: v
        for k, v in os.environ.items()
        if not re.search(r"(?i)(OPENAI|DEEPSEEK|ASCLII|_KEY$|TOKEN|PASSWORD|SECRET|CREDENTIAL)", k)
    }
