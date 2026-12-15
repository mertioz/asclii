"""Réduction des résultats avant leur première soumission. Le journal de reprise reste indépendant."""

from __future__ import annotations

import json
import re
from itertools import groupby

from .common import Problem, fingerprint, json_string
from .efficiency import SIGNAL, SKIP, Policy, shorten

LOGS = {"run_shell", "start_process", "process_output"}
READS = {"read_file", "list_files", "search", "git_diff", "git_status", "mcp_tools", "mcp_call", "delegate"}
ERROR = re.compile(
    r"(?i)\b(error|exception|assert\w*|fail\w*|fatal|invalid|panic|traceback|failed|erreur|échec|introuvable|refusé|tests? passed|warning[s]?)\b"
)
LINE = re.compile(r"^ *\d+  ", re.M)
ANSI = re.compile(r"\x1b\[[\d;?]*[ -/]*[@-~]")
MAX_STORED = 2_000_000


def _source(value, args):
    head, _, lines = value.partition("\n")
    if " · sha256 " not in head:
        return value
    name = head.split(" · sha256 ", 1)[0]
    start = args.get("start", 1)
    content = LINE.sub("", lines)
    count = len(lines.splitlines())
    end = max(start, start + count - 1)
    # Le numéro initial permet de retrouver chaque ligne sans répéter un compteur devant le code.
    return f"{name} · L{start}–{end}\n{content}"


def _unique_log_lines(text):
    """Les répétitions exactes d'un journal n'apportent pas de preuve supplémentaire."""
    result = []
    for line, occurrences in groupby(text.splitlines()):
        n = sum(1 for _ in occurrences)
        if n > 2:
            result.append(f"{line}  [×{n}]")
        else:
            result.extend([line] * n)
    return "\n".join(result)


def _window(text, limit, *, logs=False):
    if len(text) <= limit:
        return text
    if not logs:
        return shorten(text, limit)
    # Conserver le début (statut, commande), les diagnostics même au milieu, puis le bilan.
    head = limit // 5
    tail = limit * 2 // 5
    mid = text[head:-tail]
    selected = []
    used = 0
    lines = mid.splitlines()
    for i, line in enumerate(lines):
        if not ERROR.search(line):
            continue
        for num in range(max(0, i - 1), min(len(lines), i + 3)):
            if selected and num <= selected[-1][0]:
                continue
            chunk = shorten(lines[num], min(380, max(70, limit // 8)))
            if used + len(chunk) + 1 > limit - head - tail - 32:
                break
            selected.append((num, chunk))
            used += len(chunk) + 1
        if used > limit - head - tail - 190:
            break
    if not selected:
        return shorten(text, limit)
    return (text[:head] + "\n[…]\n" + "\n".join(line for _, line in selected) + "\n[…]\n" + text[-tail:])[
        :limit
    ]


def remember(state, ref, value):
    saved = state.setdefault("saved_outputs", {})
    if ref in saved:
        return
    while saved and (sum(map(len, saved.values())) + len(value) > MAX_STORED or len(saved) >= 96):
        saved.pop(next(iter(saved)))
    if len(value) <= MAX_STORED:
        saved[ref] = value


def saved_page(state, args, limit):
    ref = args["ref"]
    text = state.get("saved_outputs", {}).get(ref)
    if text is None:
        raise Problem("Référence absente ou expirée. Relis la source si nécessaire.")
    start = args["offset"]
    if not 0 <= start < len(text):
        raise Problem(f"Décalage attendu entre 0 et {len(text) - 1}.")
    end = min(len(text), start + max(256, limit - 90))
    return f"{ref} [{start}:{end}] / {len(text)} caractères\n" + text[start:end]


def reduce_result(state, call, raw, policy: Policy, quota):
    name = call["name"]
    if name == "read_saved_output" or not raw:
        return raw
    try:
        args = json.loads(call["arguments"])
    except (ValueError, TypeError):
        args = {}
    if not isinstance(args, dict):
        args = {}
    value = _source(raw, args) if name == "read_file" else raw
    logs = name in LOGS
    if logs:
        value = ANSI.sub("", value)
    if len(value) < 300:
        return value
    ref = "r" + fingerprint(value.encode())[:14]
    index = state.setdefault("seen_outputs", {})
    saved = state.get("saved_outputs", {})
    if ref in index and ref in saved and name in READS | {"process_output"}:
        state["duplicate_results"] = state.get("duplicate_results", 0) + 1
        return f"Résultat inchangé · {ref}, déjà fourni à l’étape {index[ref]}. Si besoin, read_saved_output(ref='{ref}', offset=0)."
    limit = min(
        quota, policy.output if logs or name in ("search", "list_files", "mcp_tools") else policy.tool
    )
    text = _unique_log_lines(value) if logs else value
    shortened = len(text) > limit
    if shortened or name in READS | {"process_output"} or text != value:
        remember(state, ref, value)
        if ref in state["saved_outputs"]:
            index[ref] = state["count"]
    if shortened or text != value:
        state["reduced_results"] = state.get("reduced_results", 0) + 1
        if ref in state.get("saved_outputs", {}):
            note = f"\n[Extrait · {len(value)} caractères. Suite ou détail par read_saved_output(ref='{ref}', offset=0).]"
        else:
            note = "\n[Extrait. Relis une zone plus précise si nécessaire.]"
        text = _window(text, max(120, limit - len(note)), logs=logs) + note
    return text


def record_round(state, call, raw):
    """Repérer les boucles sur des résultats identiques, même avec des identifiants d'appel différents."""
    name = call["name"]
    try:
        args = json.loads(call["arguments"])
    except (ValueError, TypeError):
        args = call["arguments"]
    signature = json.dumps([name, args], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if name in LOGS:
        raw = re.sub(r"^PID \d+ · ", "", raw)
    state.setdefault("round_signals", []).append(fingerprint((signature + "\n" + raw).encode()))
    # En cas d'échec, l'agent peut corriger son approche. Le garde-fou porte sur la répétition exacte.
    # Une succession de plans identiques est elle aussi une boucle improductive.


def stuck(state):
    signals = state.pop("round_signals", [])
    if not signals:
        return False
    last = state.setdefault("last_rounds", [])
    last.append(fingerprint(json_string(sorted(signals)).encode()))
    del last[:-9]
    for n in (1, 2, 3):
        if len(last) >= 3 * n and last[-n:] == last[-2 * n : -n] == last[-3 * n : -2 * n]:
            state["last_rounds"] = []
            return True
    return False


def attachment_excerpt(value, question, limit):
    """Sélection éco de passages par position et par termes, avant le premier envoi."""
    if len(value) <= limit:
        return value
    head = limit // 3
    tail = limit // 4
    tokens = {v.casefold().strip(".-/") for v in SIGNAL.findall(question[:3000])} - SKIP
    tokens = {t for t in tokens if len(t) >= 4}
    middle = value[head:-tail]
    ranked = []
    for match in re.finditer(r"[^\n]{1,500}", middle):
        line = match[0]
        words = {w.casefold().strip(".-/") for w in SIGNAL.findall(line)}
        score = sum(2 + len(word) // 4 for word in words & tokens)
        if re.match(r"\s*(?:class |def |function |interface |export |impl |struct |@@ |diff --git )", line):
            score += 1
        if score:
            ranked.append((-score, match.start()))
    fragments = []
    left = limit - head - tail - 32
    for _, pos in sorted(ranked):
        if left < 80:
            break
        if any(abs(pos - x) < 440 for x, _ in fragments):
            continue
        fragment = middle[max(0, pos - 80) : pos + 430][: max(0, left - 12)]
        fragments.append((pos, fragment))
        left -= len(fragment) + 6
    selected = [frag for _, frag in sorted(fragments)]
    return "\n[…]\n".join([value[:head], *selected, value[-tail:]])[:limit]
