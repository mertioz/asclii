"""Pièces jointes locales et import de transcriptions sans outils ni secrets."""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path

from .common import Problem, clip, redact, safe_text, unquote
from .workspace import Workspace, linked

MEDIA = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".pdf": "application/pdf",
}


def attach(ws: Workspace, value: str, secret="") -> dict:
    path = ws.path(unquote(value))
    rel = ws.rel(path)
    if not path.is_file():
        raise Problem(f"Fichier absent · {rel}")
    if path.suffix.lower() not in MEDIA:
        content = redact(ws.read(rel), secret)
        if len(content) > 180000:
            raise Problem(
                "Pièce jointe texte de plus de 180 000 caractères. Demande à l’agent d’en lire des extraits."
            )
        return {"type": "text", "name": rel, "text": f"Fichier fourni par l'utilisateur · {rel}\n{content}"}
    if path.stat().st_size > 18 * 1024 * 1024:
        raise Problem("Pièce jointe limitée à 18 Mo.")
    mime = MEDIA[path.suffix.lower()]
    url = "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode()
    if mime.startswith("image/"):
        return {"type": "input_image", "image_url": url, "name": rel}
    if mime.startswith("audio/"):
        return {"type": "input_audio", "audio_url": url, "name": rel}
    return {"type": "input_file", "filename": path.name, "file_data": url, "name": rel}


def expand_mentions(ws: Workspace, text: str, attachments: list, secret="") -> list:
    items = []
    seen = set()
    for item in attachments:
        identity = (
            item.get("type"),
            os.path.normcase(item.get("name", "")),
            item.get("text"),
            item.get("image_url"),
            item.get("file_data"),
            item.get("audio_url"),
        )
        if identity not in seen:
            items.append(item)
            seen.add(identity)
    for match in re.finditer(r'(?:^|\s)@(?:"([^"\n]+)"|([^\s,;!?]+))', text):
        rel = match[1] or match[2].rstrip(".)")
        if not rel:
            continue
        path = ws.path(rel)
        if path.is_file() and all(
            os.path.normcase(item.get("name", "")) != os.path.normcase(ws.rel(path)) for item in items
        ):
            items.append(attach(ws, rel, secret))
    if len(items) > 16 or sum(len(str(d)) for d in items) > 40_000_000:
        raise Problem("Maximum 16 pièces et 40 Mo encodés par demande.")
    return items


def transcript(session, *, last=False) -> str:
    parts = ["# " + session.name + "\n"]
    for i, turn in enumerate(session.turns[-1:] if last else session.turns, start=1):
        parts.extend(
            [
                f"## {i} · Toi\n",
                turn["user"] + "\n",
                f"## ASCLII · {turn.get('agent', '')} · {turn.get('model', '')}\n",
                turn["assistant"] + "\n",
            ]
        )
    return redact("\n".join(parts))


def transcript_paths(kind: str, root: Path, session_id: str = "") -> list[Path]:
    if session_id and not re.fullmatch(r"[a-zA-Z0-9_-]{5,90}", session_id):
        raise Problem("Identifiant invalide.")
    base = Path.home() / (".codex/sessions" if kind == "codex" else ".claude/projects")
    if kind == "claude":
        project = re.sub("[^a-zA-Z0-9-]", "-", str(root))
        base = base / project
    if not base.is_dir():
        return []
    pattern = f"*{session_id}*.jsonl"
    candidates = sorted(
        (p for p in base.rglob(pattern) if not linked(p)), key=lambda p: p.stat().st_mtime, reverse=True
    )
    found = []
    for path in candidates[:500]:
        if not path.resolve().is_relative_to(base.resolve()):
            continue
        if kind == "codex" and not session_id:
            try:
                with path.open(encoding="utf-8-sig") as file:
                    meta = json.loads(file.readline(2000000)).get("payload", {})
                if not meta.get("cwd") or Path(meta["cwd"]).resolve() != root:
                    continue
            except (OSError, ValueError):
                continue
        found.append(path)
        if len(found) == 10:
            break
    return found


def import_messages(path: Path, kind: str) -> list[dict]:
    if not path.is_file() or linked(path) or path.stat().st_size > 100_000_000:
        raise Problem("Transcription absente ou supérieure à 100 Mo.")
    turns = []
    with path.open(encoding="utf-8-sig") as file:
        for line in file:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if kind == "codex":
                if row.get("type") != "event_msg":
                    continue
                msg = row.get("payload", {})
                role = {"user_message": "user", "agent_message": "assistant"}.get(msg.get("type"))
                text = msg.get("message", "")
            else:
                role = row.get("type")
                msg = row.get("message", {})
                if role not in ("user", "assistant") or not isinstance(msg, dict) or row.get("isMeta"):
                    continue
                content = msg.get("content", "")
                text = (
                    content
                    if isinstance(content, str)
                    else "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
                )
            if role and isinstance(text, str) and text.strip():
                text = redact(clip(safe_text(text), 100000))
                if role == "user":
                    turns.append(
                        {
                            "user": text,
                            "assistant": "",
                            "steps": [],
                            "changes": [],
                            "model": kind,
                            "agent": "import",
                        }
                    )
                elif turns:
                    turns[-1]["assistant"] = (turns[-1]["assistant"] + "\n" + text).strip()
    if not turns:
        raise Problem("Aucun dialogue utilisateur/assistant compatible.")
    return turns
