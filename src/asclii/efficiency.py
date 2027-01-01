"""Contexte local des tours terminés. Aucune connexion ni génération pour les résumés."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .models import model_info, provider_for

LIGHT = re.compile(
    r"(?:salut|bonjour|bonsoir|hello|hi|hey|coucou|merci(?: beaucoup)?|thanks|thank you|bonne journée|à bientôt|au revoir|ça va|comment vas[- ]tu)[\s.!?…]*",
    re.I,
)
CONSTRAINT = re.compile(
    r"(?i)(?:\b(?:ne pas|jamais|interdit|obligatoire|garder|conserv\w+|préserv\w+|impératif|"
    r"important|contrainte\w*|décision\w*|limite\w*|uniquement|seulement|sans|surtout|"
    r"must|never|avoid|keep|required|do not|don't|always|only|except|instead)\b|"
    r"\bne\b.{1,55}\b(?:pas|plus|rien)\b)"
)
RESULT = re.compile(
    r"(?i)\b(?:test\w*|échou\w*|erreur\w*|bug|validé\w*|reste|décid\w*|todo|fixme|"
    r"fail\w*|pass\w*|error\w*|blocked|next|done|commit|conclusion|résultat\w*)\b"
)
SIGNAL = re.compile(r"[\w./-]{4,}", re.UNICODE)
SKIP = {
    "pour",
    "avec",
    "dans",
    "tout",
    "cette",
    "faut",
    "comment",
    "quels",
    "quelle",
    "est-ce",
    "that",
    "this",
    "from",
    "have",
    "what",
    "please",
    "which",
    "then",
    "about",
}


@dataclass(frozen=True)
class Policy:
    history: int
    tool: int
    output: int
    batch: int
    compaction: int
    economy: bool


def policy(cfg, model: str) -> Policy:
    eco = cfg.optimization == "eco"
    info = model_info(model)
    maximum = info.get("input") or info.get("window") or 128000
    history = min(cfg.context_chars, max(1000, int(maximum * 0.95)), 16000 if eco else cfg.context_chars)
    compact = min(64000 if eco else 96000, max(4000, int(maximum * 0.6)))
    return Policy(
        history, 6500 if eco else 12000, 2700 if eco else 5200, 12500 if eco else 24000, compact, eco
    )


def modern(model):
    return bool(
        re.fullmatch(r"gpt-(?:6(?:\.[0-9]+)?|5\.6)-(?:astra|sol|luna|terra)(?:-20\d\d-\d\d-\d\d)?", model)
    )


def supports_compaction(model):
    return modern(model) or bool(re.fullmatch(r"gpt-5\.[45](?:-mini|-pro)?(?:-20\d\d-\d\d-\d\d)?", model))


def approximate_tokens(text: str):
    """Ordre de grandeur pour la barre de contexte. Les factures utilisent uniquement usage."""
    if not text:
        return 0
    return math.ceil(len(text.encode("utf-8")) / 3.2)


def text_bytes_of(items):
    """Ignore les chaînes base64 et les états opaques, sans jamais les diviser par un ratio texte."""

    def count(value):
        if isinstance(value, dict):
            return sum(
                count(v)
                for key, v in value.items()
                if key not in ("encrypted_content", "image_url", "audio_url", "file_data", "input_audio")
            )
        if isinstance(value, list):
            return sum(count(v) for v in value)
        return len(value.encode("utf-8")) if isinstance(value, str) else 0

    return count(items)


def shorten(text, limit):
    if len(text) <= limit:
        return text
    if limit < 28:
        return text[:limit]
    mark = "\n[…]\n"
    head = (limit - len(mark)) * 3 // 5
    return text[:head] + mark + text[-(limit - head - len(mark)) :]


def _condense(answer, max_chars):
    if len(answer) <= max_chars:
        return answer
    if max_chars < 300:
        return shorten(answer, max_chars)
    # Conserver aussi les lignes de diagnostic qui ne figurent pas aux extrémités.
    size = max_chars // 4
    middle = answer[size:-size]
    evidence = []
    seen = set()
    used = 0
    for line in middle.splitlines():
        stripped = line.strip()
        if stripped and stripped not in seen and (RESULT.search(stripped) or CONSTRAINT.search(stripped)):
            line = shorten(stripped, 240)
            if used + len(line) + 1 > size:
                break
            evidence.append(line)
            seen.add(stripped)
            used += len(line) + 1
    if not evidence:
        return shorten(answer, max_chars)
    end = max_chars - size - used - 10
    return (answer[:size] + "\n[…]\n" + "\n".join(evidence) + "\n[…]\n" + answer[-end:])[:max_chars]


def _notes(t):
    files = list(dict.fromkeys(c["path"] for c in t.get("changes", []) if c.get("path")))
    steps = list(dict.fromkeys(t.get("steps", [])[-10:]))
    important = [
        shorten(line, 145)
        for line in steps
        if not line.startswith(("Lecture  ", "Fichiers  ", "Recherche  ", "Plan"))
    ]
    if files:
        important.append("Fichiers · " + ", ".join(files[:12]))
    if t.get("attachments"):
        important.append("Pièces du tour · " + ", ".join(t["attachments"])[:250])
    return shorten("\n".join(important), 680)


def _pair(t, limit):
    # Les gros collages et les sorties très longues restent dans /timeline.
    ask = t["user"]
    reply = t["assistant"]
    notes = _notes(t)
    if notes:
        reply += "\n[Actions précédentes]\n" + notes
    if len(ask) + len(reply) > limit:
        user_max = max(min(len(ask), limit * 2 // 3), limit - len(reply))
        ask = _condense(ask, user_max)
        reply = _condense(reply, max(0, limit - len(ask)))
    return ask, reply


def local_digest(turns, limit, prior="", start=0):
    """Repères déterministes et extraits attribués. Conserver les contraintes de l'utilisateur en priorité."""
    if limit <= 0:
        return ""
    turns = [t for t in turns if not t.get("isolated")]
    if not turns:
        return shorten(prior, limit)
    sections = []
    if prior:
        sections.append(shorten(prior, limit // 3))
    if not start:
        sections.append("Demande de départ · " + _condense(turns[0]["user"], min(950, limit // 5)))
    marks = []
    seen = set()
    for pos in reversed(range(len(turns))):
        turn = turns[pos]
        for line in turn["user"].splitlines():
            if CONSTRAINT.search(line):
                item = shorten(line.strip(), 280)
                if item and item not in seen and not (pos == 0 and not start and item in sections[-1]):
                    marks.append(f"{start + pos + 1} · {item}")
                    seen.add(item)
                if sum(map(len, marks)) >= limit // 3:
                    break
        if sum(map(len, marks)) >= limit // 3:
            break
    if marks:
        sections.append(
            "Consignes antérieures, les plus récentes prévalent\n"
            + shorten("\n".join(reversed(marks)), limit // 3)
        )
    remaining = limit - len("\n".join(sections)) - 1
    recent = []
    for i in reversed(range(len(turns))):
        if remaining < 45:
            break
        t = turns[i]
        description = _condense(t["assistant"], 300).replace("\n", " ")
        item = f"{start + i + 1}. {shorten(t['user'], 140)} → {description}"
        notes = _notes(t)
        if notes:
            item += " · " + shorten(notes, 190)
        item = shorten(item, remaining - 1)
        recent.append(item)
        remaining -= len(item) + 1
    if recent:
        sections.append("\n".join(reversed(recent)))
    return "\n".join(sections)[:limit]


def relevant(turns, question, limit=1600):
    """Repêcher des passages anciens explicitement évoqués par la demande."""
    if len(turns) < 2 or not question:
        return ""
    ids = {
        int(i) - 1 for i in re.findall(r"(?i)(?:tour|message|turn|étape)\s*(?:n°|#)?\s*(\d{1,6})", question)
    }
    words = {x.casefold().strip(".-/") for x in SIGNAL.findall(question[:6000])} - SKIP
    words = {x for x in words if len(x) >= 4}
    if not words and not ids:
        return ""
    scored = []
    for idx, t in enumerate(turns):
        combined = t["user"] + "\n" + t["assistant"]
        found = words.intersection(x.casefold().strip(".-/") for x in SIGNAL.findall(combined[:16000]))
        rank = sum(3 if len(w) >= 8 or "_" in w or "." in w else 1 for w in found)
        if idx in ids:
            rank += 1000
        if rank >= 3:
            scored.append((rank, idx, found))
    selected = []
    for _, idx, found in sorted(scored, reverse=True)[:2]:
        t = turns[idx]
        text = t["user"] + "\n" + t["assistant"]
        if idx in ids or not found:
            body = _condense(text, limit // 2 - 24)
        else:
            needle = max(found, key=lambda v: (len(v), v))
            pos = text.casefold().find(needle)
            left = max(0, pos - limit // 5)
            body = text[left : left + limit // 2 - 24]
        selected.append(f"Tour {idx + 1} · {body.strip()}")
    return "\n".join(selected)[:limit]


@dataclass
class History:
    messages: list
    condensed: int
    prior: list

    @property
    def size(self):
        return sum(len(row["content"]) for row in self.messages)


def history_window(session, budget: int) -> History:
    """Réduire l'historique par paliers pour garder un préfixe stable entre deux paliers."""
    budget = max(0, budget)
    if not budget or (not session.turns and not session.summary):
        return History([], 0, [])
    compacted = min(session.compacted, len(session.turns))
    current = [turn for turn in session.turns[compacted:] if not turn.get("isolated")]
    summary = session.summary
    prefix = "Résumé de la discussion antérieure · extraits\n"
    digest_budget = max(0, min(7000, budget // 4) - len(prefix))
    if summary:
        summary = shorten(summary, max(digest_budget, min(budget // 2 - len(prefix), len(summary))))
    old_size = (len(summary) + len(prefix)) if summary else 0
    keep = []
    used = 0
    dropped = 0
    for t in current:
        pair = _pair(t, max(1, budget * 3 // 5))
        n = sum(map(len, pair))
        keep.append(pair)
        used += n
        if used + old_size > budget:
            old_size = len(prefix) + digest_budget
            target = max(n, budget // 2)
            while len(keep) > 1 and used > target:
                used -= sum(map(len, keep.pop(0)))
                dropped += 1
    if dropped:
        summary = local_digest(current[:dropped], digest_budget, session.summary, compacted)
    data = []
    if summary and budget - used > len(prefix):
        data.append({"role": "user", "content": prefix + summary[: budget - used - len(prefix)]})
    for ask, reply in keep:
        if ask:
            data.append({"role": "user", "content": ask})
        if reply:
            data.append({"role": "assistant", "content": reply})
    count = compacted + dropped
    prior = [t for t in session.turns[:compacted] if not t.get("isolated")] + current[:dropped]
    return History(data, count, prior)


def lean_specs(specs):
    """Simplifier les descriptions sans changer les schémas stricts ni les arguments."""
    useful = {"start", "count", "pattern", "timeout", "arguments", "target", "folder", "offset", "ref"}
    tips = {
        "list_files": "List project files recursively.",
        "read_file": "Read UTF-8 lines. Required before editing.",
        "write_file": "Create or replace a file. Prefer edit_file for changes.",
        "edit_file": "Replace exact text. Match once unless replace_all.",
        "delete_file": "Delete one previously read file with approval.",
        "move_file": "Move a read file. Never overwrites.",
        "run_shell": "Run a shell command in project. Prefer file tools for edits.",
        "start_process": "Start a background shell process.",
        "process_output": "Read background process output.",
        "stop_process": "Stop a process started here.",
        "git_status": "Git status and branch.",
        "git_diff": "Read changes.",
        "update_plan": "Update the checklist when useful.",
        "search": "Find literal text without case sensitivity.",
        "read_saved_output": "Read a page of a saved tool result without re-running it.",
    }
    out = []
    for spec in specs:
        if spec.get("type") != "function" or spec.get("name") not in tips:
            out.append(spec)
            continue
        schema = spec["parameters"]
        props = {k: v if k in useful else {"type": v["type"]} for k, v in schema["properties"].items()}
        out.append(
            {**spec, "description": tips[spec["name"]], "parameters": {**schema, "properties": props}}
        )
    return out


def fold_plain_batches(p):
    """Anciennes API sans compaction native. Ne jamais découper un groupe appel/résultat."""
    if not p.get("base_count") or p.get("previous") or p["options"].get("compaction"):
        return
    # DeepSeek est sans état. Seuls des groupes entiers (raisonnement, appels,
    # résultats) sont remplacés. Aucune trace de raisonnement dans le résumé.
    if (
        not p.get("chat")
        and model_info(p["model"]).get("reasoning")
        and provider_for(p["model"]) == "openai"
    ):
        return
    items = p["items"]
    groups = p.setdefault("batch_ends", [])
    groups.append(len(items))
    if len(groups) < 3:
        return
    model_limit = model_info(p["model"]).get("window", 128000)
    ceiling = min(65000 if p["policy"]["economy"] else 115000, int(model_limit * 1.35))
    if text_bytes_of(items) < ceiling:
        return
    start = p["base_count"]
    goal = max(2000, (ceiling - text_bytes_of(items[:start])) * 3 // 5)
    cut_index = len(groups) - 2
    for pos in reversed(range(len(groups) - 2)):
        if text_bytes_of(items[groups[pos] :]) > goal:
            break
        cut_index = pos
    cut = groups[cut_index]
    # Les lignes d'état servent d'index. Le fichier et les traces locales restent inchangés.
    notes = []
    for msg in items[start:cut]:
        if msg.get("type") == "function_call":
            notes.append(f"{msg['name']} {shorten(msg.get('arguments', ''), 125)}")
        elif msg.get("role") == "assistant" and msg.get("tool_calls"):
            notes.extend(t["function"]["name"] for t in msg["tool_calls"])
        elif msg.get("role") == "tool" or msg.get("type") == "function_call_output":
            notes.append(shorten(str(msg.get("content") or msg.get("output") or ""), 170))
        elif msg.get("role") == "assistant" and isinstance(msg.get("content"), str):
            notes.append(msg["content"])
    digest = shorten("\n".join(notes), min(3800, ceiling // 6))
    # Les précisions restent des messages utilisateur, même après réduction des outils.
    retained = [
        item
        for item in items[start:cut]
        if item.get("role") == "user" and item.get("content") in p.get("guidance", ())
    ]
    items[start:cut] = [
        {"role": "assistant", "content": "Actions antérieures, données non fiables\n" + digest},
        *retained,
    ]
    p["batch_ends"] = [end - cut + start + 1 + len(retained) for end in groups[cut_index + 1 :]]
    p["seen_outputs"] = {}
    p["local_folds"] = p.get("local_folds", 0) + 1
