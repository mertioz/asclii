"""Rapports locaux reproductibles, sans envoi réseau ni dépendance à un service externe."""

from __future__ import annotations

import hashlib
import json
import re
import stat
import tomllib
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from .common import (
    SECRET_ASSIGN,
    SECRETS,
    Problem,
    atomic_write,
    fingerprint,
    identifier,
    json_string,
    load_json,
    redact,
    timestamp,
)
from .workspace import MAX_FILE

ACTIONS = (
    "audit",
    "inventory",
    "secrets",
    "permissions",
    "config",
    "deps",
    "sbom",
    "hash",
    "checksums",
    "duplicates",
    "timeline",
    "baseline",
    "diff",
    "logs",
    "indicators",
    "sarif",
    "har",
    "archive",
)
KEY = re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")
LOG_RULES = {
    "auth_failure": re.compile(
        r"failed password|invalid user|authentication failure|login failed|failed login|4625\b", re.I
    ),
    "auth_success": re.compile(r"accepted (?:password|publickey)|login successful|4624\b", re.I),
    "denied": re.compile(r"access denied|permission denied|forbidden|\b(?:401|403)\b", re.I),
    "error": re.compile(r"\b(?:error|fatal|critical|5\d\d)\b", re.I),
}
MANIFESTS = {
    "package.json",
    "package-lock.json",
    "pyproject.toml",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    "go.mod",
}
PIN = re.compile(r"^([\w.-]+)(?:\[[^]]+\])?\s*(.*)$")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files(ws, target):
    base = ws.path(target)
    if base.is_file():
        yield base
    else:
        for name in ws.files(ws.rel(base), limit=10001):
            path = ws.path(name)
            if path.is_file():
                yield path


def dependencies(name, text):
    if name.startswith("requirements"):
        for line in text.splitlines():
            match = PIN.match(line.split("#")[0].strip())
            if match:
                yield "pypi", match[1], match[2].split(";")[0].strip()
    elif name in ("package.json", "package-lock.json"):
        obj = json.loads(text)
        if name == "package.json":
            for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                for package, version in obj.get(section, {}).items():
                    yield "npm", package, version
        else:
            for loc, record in obj.get("packages", {}).items():
                if loc:
                    yield (
                        "npm",
                        record.get("name") or loc.split("node_modules/")[-1],
                        record.get("version", ""),
                    )
            if not obj.get("packages"):
                for package, record in obj.get("dependencies", {}).items():
                    yield "npm", package, record.get("version", "")
    elif name == "go.mod":
        for line in text.splitlines():
            pair = re.match(r"\s*(?:require\s+)?(\S+)\s+(v\S+)", line)
            if pair:
                yield "go", pair[1], pair[2]
    elif name in MANIFESTS:
        obj = tomllib.loads(text)
        if name == "pyproject.toml":
            project = obj.get("project", {})
            groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values()]
            for group in groups:
                for dep in group:
                    if match := PIN.match(dep):
                        yield "pypi", match[1], match[2].split(";")[0].strip()
        else:
            for record in obj.get("package", []):
                yield "cargo" if name == "Cargo.lock" else "pypi", record["name"], record.get("version", "")


def config_rules(name, lines):
    if name.startswith("Dockerfile"):
        user = ""
        for i, line in enumerate(lines, 1):
            parts = line.strip().split()
            if len(parts) < 2:
                continue
            if parts[0].upper() == "FROM":
                user = ""
                if parts[-1].endswith(":latest"):
                    yield i, "image_latest"
            if parts[0].upper() == "USER":
                user = parts[1].split(":")[0]
        if user in ("root", "0"):
            yield 0, "container_root"
    if name.endswith((".yaml", ".yml")):
        for i, line in enumerate(lines, 1):
            if re.match(r"\s*(privileged|hostNetwork|hostPID)\s*:\s*true\b", line, re.I):
                yield i, "privileged_option"
            if re.match(r"\s*permissions:\s*write-all\b", line):
                yield i, "workflow_write_all"


def project(ws, action, target, indicators=None, exclude=None):
    findings = []
    skipped = []
    components = set()
    kinds = Counter()
    size = 0
    count = 0
    for path in files(ws, target):
        if path == exclude:
            continue
        if count >= 10000:
            skipped.append("Limite de 10 000 fichiers atteinte")
            break
        rel = ws.rel(path)
        count += 1
        info = path.stat()
        size += info.st_size
        kinds[path.suffix.lower() or "sans extension"] += 1
        if action in ("audit", "permissions"):
            if info.st_mode & stat.S_IWOTH:
                findings.append({"rule": "world_writable", "file": rel})
            if info.st_mode & (stat.S_ISUID | stat.S_ISGID):
                findings.append({"rule": "set_id", "file": rel})
        if action in ("permissions", "inventory"):
            continue
        manifest = path.name in MANIFESTS or (
            path.name.startswith("requirements") and path.suffix in (".txt", ".lock", ".in")
        )
        if action in ("deps", "sbom") and not manifest:
            continue
        if info.st_size > MAX_FILE:
            skipped.append(rel)
            continue
        try:
            text = path.read_text("utf-8-sig")
        except (UnicodeError, OSError):
            skipped.append(rel)
            continue
        if "\x00" in text:
            skipped.append(rel)
            continue
        if manifest and action in ("audit", "deps", "sbom"):
            try:
                for system, name, version in dependencies(path.name, text):
                    if not isinstance(name, str) or not isinstance(version, str):
                        raise ValueError
                    if "://" in version or " @ " in version or version.startswith("@"):
                        version = "[source externe]"
                    components.add((system, name, version, rel))
            except (ValueError, TypeError, AttributeError, KeyError):
                skipped.append(rel)
        if action in ("audit", "config"):
            findings.extend(
                {"rule": rule, "file": rel, "line": n}
                for n, rule in config_rules(path.name, text.splitlines())
            )
        if action in ("audit", "secrets", "indicators"):
            for number, line in enumerate(text.splitlines(), 1):
                if indicators:
                    for idx, token in indicators:
                        if token in line.casefold():
                            findings.append({"rule": "indicator", "id": idx, "file": rel, "line": number})
                elif SECRETS.search(line) or KEY.search(line) or SECRET_ASSIGN.search(line):
                    findings.append({"rule": "possible_secret", "file": rel, "line": number})
    inventory = {"files": count, "bytes": size, "types": dict(kinds.most_common()), "skipped": skipped}
    if action == "sbom":
        records = []
        for system, name, version, rel in sorted(components):
            item = {
                "type": "library",
                "name": name,
                "properties": [
                    {"name": "asclii:ecosystem", "value": system},
                    {"name": "asclii:manifest", "value": rel},
                ],
            }
            if version:
                if re.fullmatch(r"(?:==)?v?\d[\w.+-]*", version):
                    item["version"] = version.removeprefix("==")
                else:
                    item["properties"].append({"name": "asclii:constraint", "value": version})
            records.append(item)
        return {
            "bomFormat": "CycloneDX",
            "specVersion": "1.5",
            "version": 1,
            "components": records,
            "properties": [{"name": "asclii:skipped", "value": json_string(skipped)}],
        }
    if action in ("audit", "deps"):
        inventory["dependencies"] = [
            {"system": t, "name": n, "version": v, "file": f} for t, n, v, f in sorted(components)
        ]
    return {"findings_count": len(findings), "findings": findings, **inventory}


def analyze_log(ws, target):
    counts = Counter()
    locations = {}
    with ws.path(target).open(encoding="utf-8", errors="replace") as log:
        for n, line in enumerate(log, 1):
            counts["lines"] += 1
            for key, pattern in LOG_RULES.items():
                if pattern.search(line):
                    counts[key] += 1
                    if len(locations.setdefault(key, [])) < 20:
                        locations[key].append(n)
    return {"counts": dict(counts), "sample_lines": locations}


def imported(ws, action, target):
    if action == "archive":
        with zipfile.ZipFile(ws.path(target)) as archive:
            items = archive.infolist()
            return {
                "members": len(items),
                "bytes": sum(i.file_size for i in items),
                "encrypted": sum(bool(i.flag_bits & 1) for i in items),
                "unsafe_paths": [
                    i.filename
                    for i in items
                    if ".." in PurePosixPath(i.filename.replace("\\", "/")).parts
                    or re.match(r"^(?:[/\\]|[a-zA-Z]:)", i.filename)
                ],
                "links": [i.filename for i in items if stat.S_ISLNK(i.external_attr >> 16)],
            }
    data = json.loads(ws.read(target))
    if action == "sarif":
        results = [r for run in data["runs"] for r in run.get("results", [])]
        return {
            "results": len(results),
            "levels": dict(Counter(r.get("level", "unknown") for r in results)),
            "rules": dict(Counter(r.get("ruleId", "unknown") for r in results)),
        }
    entries = data["log"]["entries"]
    hosts = Counter()
    codes = Counter()
    plain = 0
    for entry in entries:
        url = urlsplit(entry["request"]["url"])
        hosts[url.hostname or "?"] += 1
        codes[str(entry["response"]["status"])] += 1
        plain += url.scheme == "http"
    return {"requests": len(entries), "http": plain, "hosts": dict(hosts), "status": dict(codes)}


def run(ws, home, action, target=".", option=""):
    if action not in ACTIONS:
        raise Problem("Analyse inconnue. Consulte /cyber.")
    target = target or "."
    if action == "hash":
        return {"file": ws.rel(ws.path(target)), "sha256": digest(ws.path(target))}
    if action == "checksums":
        manifest = ws.path(target)
        results = []
        for i, line in enumerate(ws.read(target).splitlines(), 1):
            if not line or line.startswith("#"):
                continue
            match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line)
            if not match:
                raise Problem(f"Ligne {i} · format SHA256SUMS attendu.")
            path = ws.path(str(manifest.parent / match[2]))
            state = "absent"
            if path.is_file():
                state = "ok" if digest(path) == match[1].lower() else "différent"
            results.append({"file": ws.rel(path), "status": state})
        if not results:
            raise Problem("Aucune empreinte à comparer.")
        return {
            "files": len(results),
            "mismatches": sum(r["status"] != "ok" for r in results),
            "results": results,
        }
    if action in ("timeline", "duplicates"):
        selected = list(files(ws, target))
        if len(selected) > 10000:
            raise Problem("Plus de 10 000 fichiers. Choisis un sous-dossier.")
        if action == "timeline":
            rows = [
                {"file": ws.rel(p), "modified": datetime.fromtimestamp(p.stat().st_mtime, UTC).isoformat()}
                for p in selected
            ]
            return {"files": len(rows), "timeline": sorted(rows, key=lambda r: r["modified"], reverse=True)}
        sizes = Counter(p.stat().st_size for p in selected)
        groups = defaultdict(list)
        for file in selected:
            if sizes[file.stat().st_size] > 1:
                groups[digest(file)].append(ws.rel(file))
        return {"files": len(selected), "duplicates": [sorted(g) for g in groups.values() if len(g) > 1]}
    if action in ("baseline", "diff"):
        folder = home / "integrity" / fingerprint(str(ws.root).encode())
        path = folder / (identifier(option or "default") + ".json")
        scope = ws.rel(ws.path(target))
        if action == "diff":
            saved = load_json(path, None)
            if not saved or saved["scope"] != scope:
                raise Problem("Repère absent pour ce dossier. Consulte /cyber baseline.")
        hashes = {ws.rel(file): digest(file) for file in files(ws, target)}
        if len(hashes) > 10000:
            raise Problem("Plus de 10 000 fichiers. Choisis un sous-dossier.")
        if action == "baseline":
            if path.exists():
                raise Problem("Ce repère existe déjà. Choisis un autre nom.")
            snapshot = {"created": timestamp(), "scope": scope, "files": hashes}
            atomic_write(path, json_string(snapshot).encode(), exclusive=True)
            return {"baseline": path.stem, "files": len(hashes), "created": snapshot["created"]}
        prior = saved["files"]
        return {
            "baseline": path.stem,
            "added": sorted(hashes.keys() - prior.keys()),
            "removed": sorted(prior.keys() - hashes.keys()),
            "modified": sorted(
                name for name in hashes.keys() & prior.keys() if hashes[name] != prior[name]
            ),
        }
    if action == "logs":
        return analyze_log(ws, target)
    if action in ("archive", "har", "sarif"):
        try:
            return imported(ws, action, target)
        except (KeyError, AttributeError, TypeError, ValueError, zipfile.BadZipFile) as exc:
            raise Problem("Fichier incompatible avec " + action) from exc
    indicators = None
    if action == "indicators":
        terms = ws.read(option).splitlines()
        indicators = [
            (n, t.strip().casefold()) for n, t in enumerate(terms, 1) if t.strip() and not t.startswith("#")
        ]
        if not indicators:
            raise Problem("Fournis une liste d’indicateurs, un par ligne.")
    return project(ws, action, target, indicators, ws.path(option) if indicators else None)


def report(ws, home, action, target=".", option="", output=""):
    result = run(ws, home, action, target, option)
    # Masquage également dans les chemins et les métadonnées des manifestes.
    value = redact(json.dumps(result, ensure_ascii=False, indent=2))
    if output:
        path = ws.path(output)
        if path.suffix.lower() != ".json" or path.exists():
            raise Problem("Choisis un nouveau fichier .json.")
        atomic_write(path, (value + "\n").encode(), exclusive=True)
        return f"Rapport · {ws.rel(path)}\n" + value
    return value
