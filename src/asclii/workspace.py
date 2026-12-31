"""Accès borné au projet pour les outils structurés, comparaisons et retour arrière."""

from __future__ import annotations

import base64
import difflib
import fnmatch
import os
import re
import shutil
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path

from pathspec import GitIgnoreSpec

from .common import Problem, atomic_write, clip, fingerprint, new_child_env, redact, unquote

SKIP = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".idea",
    ".next",
    ".nuxt",
    "target",
    ".gradle",
    "dist",
    "build",
    ".asclii",
    ".codex",
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".config",
}
PRIVATE_NAMES = {
    ".env",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "credentials",
    "credentials.json",
    "asclii-keys.json",
    "secrets.json",
    "id_rsa",
    "id_ecdsa",
    "id_ed25519",
    "id_dsa",
    "openai.dpapi",
    ".git-credentials",
    ".bash_history",
    "consolehost_history.txt",
    "application_default_credentials.json",
    "sessions.sqlite3",
}
PRIVATE_SUFFIXES = {".key", ".pfx", ".pem", ".p12", ".keystore", ".jks", ".kdbx", ".dpapi", ".ppk"}
MAX_FILE = 2_000_000


def sensitive(part: str) -> bool:
    name = part.casefold().rstrip(" .")
    return (
        name in PRIVATE_NAMES
        or name
        in SKIP.intersection(
            {".git", ".asclii", ".codex", ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".config"}
        )
        or (name.startswith("asclii-keys-") and name.endswith(".zip"))
        or name.startswith(".env.")
        and name not in (".env.example", ".env.sample", ".env.template")
        or Path(name).suffix in PRIVATE_SUFFIXES
    )


def linked(p: Path) -> bool:
    try:
        info = p.lstat()
        return (
            stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & 0x400)
            or stat.S_ISREG(info.st_mode)
            and info.st_nlink > 1
        )
    except FileNotFoundError:
        return False


def diff_text(rel: str, old: str | None, new: str | None) -> str:
    lines = difflib.unified_diff(
        (old or "").splitlines(keepends=True),
        (new or "").splitlines(keepends=True),
        fromfile="a/" + rel if old is not None else "/dev/null",
        tofile="b/" + rel if new is not None else "/dev/null",
        n=3,
    )
    return "".join(line if line.endswith("\n") else line + "\n" for line in lines)


def _encode(data: bytes | None):
    return None if data is None else base64.b64encode(data).decode("ascii")


def _decode(value: str | None):
    return None if value is None else base64.b64decode(value, validate=True)


def _raw(path: Path, limit: int = MAX_FILE) -> bytes | None:
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > limit:
        raise Problem(f"Fichier ordinaire requis, limité à {limit // 1000} ko.")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise Problem("Fichier trop volumineux.")
    return data


def _text(data: bytes | None) -> str:
    if data is None:
        raise Problem("Fichier introuvable.")
    if b"\0" in data:
        raise Problem("Fichier binaire ignoré.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeError as err:
        raise Problem("Fichier non UTF-8. Conversion manuelle nécessaire.") from err


class Workspace:
    def __init__(self, root: Path, home: Path | None = None):
        self.root = root.resolve(strict=True)
        self.private = home.resolve() if home else None
        if not self.root.is_dir():
            raise Problem("Dossier de projet introuvable.")

    def path(self, value: str, *, private=False) -> Path:
        raw = unquote(value)
        if not raw or any(ord(c) < 32 for c in raw) or raw.startswith(("\\\\", "//")):
            raise Problem("Chemin de projet invalide.")
        p = Path(raw)
        if p.drive and not p.is_absolute() or p.root and not p.is_absolute():
            raise Problem("Chemin ambigu. Fournis un chemin relatif au projet.")
        p = p if p.is_absolute() else self.root / p
        try:
            rel = p.relative_to(self.root)
        except ValueError as ex:
            raise Problem("Ce chemin sort du projet.") from ex
        cursor = self.root
        for part in rel.parts:
            if (
                part == ".."
                or ":" in part
                or part.rstrip(" .") != part
                or re.search(r'[<>"|?*]', part)
                or re.fullmatch(
                    r"(?i)(?:com[1-9]|lpt[1-9]|con|nul|prn|aux|conin\$|conout\$)(?:\..*)?", part
                )
            ):
                raise Problem("Nom de fichier interdit ou remontée de dossier.")
            if not private and sensitive(part):
                raise Problem("Chemin sensible exclu des outils de fichiers.")
            cursor /= part
            if linked(cursor):
                raise Problem("Les liens, jonctions et fichiers liés sont exclus.")
        resolved = cursor.resolve()
        if not resolved.is_relative_to(self.root) or self.private and resolved.is_relative_to(self.private):
            raise Problem("Chemin hors projet ou dans les données privées d’ASCLII.")
        if not private and any(sensitive(p) for p in resolved.relative_to(self.root).parts):
            raise Problem("Chemin sensible.")
        return resolved

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def files(self, folder: str = ".", pattern: str = "*", limit: int = 10000) -> Iterator[str]:
        base = self.path(folder)
        if not base.is_dir():
            raise Problem("Dossier introuvable.")
        total = 0
        rules: dict[Path, list] = {}
        for parent, dirs, names in os.walk(base, followlinks=False, onerror=lambda _: None):
            here = Path(parent)
            specs = list(rules.get(here.parent, []))
            ignore = here / ".gitignore"
            if ".gitignore" in names and not linked(ignore) and ignore.stat().st_size < 200000:
                try:
                    specs.append(
                        (here, GitIgnoreSpec.from_lines(ignore.read_text("utf-8-sig").splitlines()))
                    )
                except (ValueError, OSError, UnicodeError):
                    pass
            rules[here] = specs

            def ignored(name, is_dir=False, here=here, specs=specs):
                if sensitive(name) or name.casefold() in SKIP or name.startswith(".asclii-"):
                    return True
                path = here / name
                if linked(path) or self.private and path == self.private:
                    return True
                return any(
                    spec.match_file(path.relative_to(loc).as_posix() + ("/" if is_dir else ""))
                    for loc, spec in specs
                )

            dirs[:] = sorted([d for d in dirs if not ignored(d, True)], key=str.casefold)
            for name in sorted(names, key=str.casefold):
                rel = self.rel(here / name)
                if (
                    fnmatch.fnmatch(rel, pattern)
                    or fnmatch.fnmatch(name, pattern)
                    or (pattern.startswith("**/") and fnmatch.fnmatch(rel, pattern[3:]))
                ) and not ignored(name):
                    yield rel
                    total += 1
                    if total >= limit:
                        return

    def read(self, name: str) -> str:
        return _text(_raw(self.path(name)))

    def read_lines(self, name: str, start: int = 1, count: int = 220) -> str:
        if start < 1 or count < 1:
            raise Problem("start et count doivent être positifs.")
        text = self.read(name)
        lines = text.splitlines()
        body = "\n".join(
            f"{i:>5}  {line}"
            for i, line in enumerate(lines[start - 1 : start - 1 + min(count, 600)], start)
        )
        return f"{name} · {len(lines)} lignes · sha256 {fingerprint(text.encode())}\n" + clip(body, 36000)

    def search(self, query: str, pattern: str = "*", folder: str = ".") -> str:
        if not query.strip():
            raise Problem("Terme manquant.")
        hits = []
        term = query.casefold()
        for rel in self.files(folder, pattern, 6000):
            try:
                content = self.read(rel)
            except (Problem, OSError):
                continue
            for n, line in enumerate(content.splitlines(), 1):
                if term in line.casefold():
                    hits.append(f"{rel}:{n}: {line[:320]}")
                    if len(hits) >= 100:
                        return "\n".join(hits) + "\n… 100 premiers résultats."
        return "\n".join(hits) or "Aucune occurrence."

    def preview(
        self, name: str, content: str | None, *, before: bytes | None = None, check=False
    ) -> tuple[dict, str]:
        path = self.path(name)
        old = _raw(path)
        if check and before != old:
            raise Problem("Fichier modifié pendant la préparation de l’édition. Relis-le.")
        old_text = _text(old) if old is not None else None
        if content is not None:
            if "\0" in content:
                raise Problem("Écriture binaire refusée.")
            if old_text and "\r\n" in old_text and "\n" not in old_text.replace("\r\n", ""):
                content = content.replace("\r\n", "\n").replace("\n", "\r\n")
            new = content.encode("utf-8-sig" if old and old.startswith(b"\xef\xbb\xbf") else "utf-8")
            if len(new) > MAX_FILE:
                raise Problem("Modification supérieure à 2 Mo.")
        else:
            new = None
        if old == new:
            raise Problem("Aucun changement.")
        rel = self.rel(path)
        change = {"path": rel, "before": _encode(old), "after": _encode(new)}
        return change, diff_text(rel, old_text, content) or f"{rel} · fichier vide"

    def edit(self, name: str, old_text: str, new_text: str, replace_all: bool = False):
        before = _raw(self.path(name))
        source = _text(before)
        matcher = old_text
        if "\r\n" in source and matcher not in source:
            matcher = matcher.replace("\r\n", "\n").replace("\n", "\r\n")
        n = source.count(matcher)
        if not matcher or not n:
            raise Problem("Texte à remplacer introuvable. Relis le fichier.")
        if n > 1 and not replace_all:
            raise Problem(f"{n} occurrences. Donne plus de contexte ou indique replace_all.")
        return self.preview(name, source.replace(matcher, new_text), before=before, check=True)

    def apply(self, changes: list[dict], *, reverse: bool = False):
        """Pré-valider tout le lot, puis remplacer chaque fichier de façon atomique."""
        desired = {}
        initial = {}
        for change in reversed(changes) if reverse else changes:
            path = self.path(change["path"])
            if path not in initial:
                initial[path] = _raw(path)
            before, after = (_decode(change[k]) for k in ("before", "after"))
            if reverse:
                before, after = after, before
            if desired.get(path, initial[path]) != before:
                raise Problem(f"Conflit dans {change['path']}. Le fichier a changé, opération refusée.")
            desired[path] = after
        completed = []

        def set_value(path, data):
            self.path(self.rel(path))
            if data is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, data)

        try:
            for path, data in desired.items():
                if _raw(path) != initial[path]:
                    raise Problem(f"Conflit pendant l’écriture de {path}.")
                set_value(path, data)
                completed.append(path)
        except BaseException:
            for path in reversed(completed):
                if _raw(path) == desired[path]:
                    set_value(path, initial[path])
            raise

    def patches(self, changes: list[dict]) -> str:
        return "\n".join(
            diff_text(
                c["path"],
                _text(_decode(c["before"])) if c["before"] is not None else None,
                _text(_decode(c["after"])) if c["after"] is not None else None,
            )
            for c in changes
        )

    def git(self, *args, ok=(0,), limit=180000) -> str:
        exe = shutil.which("git")
        if not exe:
            raise Problem("Git introuvable dans le PATH.")
        result = subprocess.run(
            [
                exe,
                "--no-pager",
                "-c",
                "core.quotepath=false",
                "-c",
                "color.ui=false",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=" + os.devnull,
                *args,
            ],
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=45,
            env={**new_child_env(), "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode not in ok:
            raise Problem(
                clip(redact(result.stderr.decode("utf-8", "replace").strip()), 1200) or "Erreur Git."
            )
        return clip(result.stdout.decode("utf-8", "replace"), limit)

    def branch(self) -> str:
        try:
            return self.git("branch", "--show-current").strip() or "HEAD"
        except (Problem, subprocess.TimeoutExpired):
            return ""

    def diff(self, mode: str = "") -> str:
        flag = ["--no-ext-diff", "--no-textconv", "--no-color"]
        if mode in ("", "uncommitted", "all"):
            has_head = bool(self.git("rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1)).strip())
            patch = self.git("diff", *flag, *(["HEAD"] if has_head else ["--cached"]), "--", ".")
            if not has_head:
                patch += self.git("diff", *flag, "--", ".")
            for name in self.git("ls-files", "--others", "--exclude-standard", "-z", "--", ".").split("\0")[
                :70
            ]:
                if not name or len(patch) > 150000:
                    break
                try:
                    new_text = self.read(name)
                    patch += diff_text(name, None, clip(new_text, 25000)) + "\n"
                except (OSError, Problem):
                    continue
        elif mode == "staged":
            patch = self.git("diff", *flag, "--cached", "--", ".")
        elif mode in ("head", "commit") or re.fullmatch(r"[a-fA-F0-9]{6,40}", mode):
            patch = self.git(
                "show", *flag, "--format=short", "HEAD" if mode in ("head", "commit") else mode, "--", "."
            )
        else:
            base = mode.removeprefix("branch").strip()
            if not base:
                for candidate in ("origin/main", "main", "master", "origin/master"):
                    if self.git("rev-parse", "--verify", "--quiet", candidate, ok=(0, 1)).strip():
                        base = candidate
                        break
            if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._/-]*", base):
                raise Problem("Base Git incorrecte. Exemple  /diff branch main")
            patch = self.git("diff", *flag, base + "...HEAD", "--", ".")
        chunks = re.split(r"(?m)(?=^diff --git )", patch)
        return redact(
            clip(
                "".join(
                    c
                    for c in chunks
                    if not any(sensitive(p) for p in re.split(r"[/\\\s]", c.partition("\n")[0]))
                ),
                180000,
            )
        )
