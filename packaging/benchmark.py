"""Comparaison hors ligne de requêtes déterministes, sans ouvrir de connexion réelle.

Utilisation · python packaging/benchmark.py. Le comptage o200k_base, facultatif,
sert de mesure reproductible du texte sérialisé. Il ne prédit pas la facture.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx

if not os.environ.get("ASCLII_BENCH_SOURCE"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
else:
    sys.path.insert(0, os.environ["ASCLII_BENCH_SOURCE"])
from asclii import __version__
from asclii.common import Problem, json_string
from asclii.engine import Engine
from asclii.extensions import Extensions
from asclii.processes import Jobs
from asclii.provider import OpenAI
from asclii.state import Session, Store
from asclii.tools import Toolbox
from asclii.workspace import Workspace


class NullConsole:
    interactive = False

    def __getattr__(self, key):
        return lambda *args, **kwargs: None


def action(name, **args):
    return {"type": "function_call", "name": name, "arguments": json_string(args)}


def short_turns(count):
    return [
        {
            "user": "Maintiens le format CSV et conserve la colonne ref_client."
            if i == 0
            else f"Étape {i} · traite module_{i}.py puis lance le test {i}.",
            "assistant": (
                f"Le module {i} a été vérifié.\n"
                + "Liste des observations intermédiaires obtenues pour la fonction de calcul du coefficient.\n"
                * 15
                + f"\nRésultat {i} correct."
            ),
            "changes": [],
            "steps": [f"Lecture module_{i}.py", f"PowerShell test {i} · code 0"],
        }
        for i in range(count)
    ]


def measure(label, root, home, *, task, history=0, steps=(), profile="balanced", enc=None):
    store = Store(home)
    if hasattr(store.config, "optimization"):
        store.config.optimization = profile
    ws = Workspace(root, home)
    ui = NullConsole()
    jobs = Jobs()
    box = Toolbox(ws, ui, store.config, jobs, {}, "full")
    s = Session(str(root))
    s.turns = short_turns(history)
    payloads = []

    def mock(req):
        assert req.url.path == "/v1/responses" and req.method == "POST"
        index = len(payloads)
        assert index <= len(steps)
        payloads.append(json.loads(req.content))
        if index < len(steps):
            block = dict(steps[index], call_id=f"call_{index}")
        else:
            block = {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Vérifié."}],
            }
        return httpx.Response(200, json={"id": f"resp_{index}", "status": "completed", "output": [block]})

    client = OpenAI("local-benchmark-000", transport=httpx.MockTransport(mock))
    engine = Engine(store, client, ui, box, Extensions(home, root, store.config))

    def logs(command, *args, **kwargs):
        return (
            "PID 1234 · code 1\n"
            + ("collecting tests ...\n" * 440)
            + "\nFAIL    tests/calcul.py:87: AssertionError: reference_mismatch\n"
            + ("suite en cours\n" * 450)
            + "\n1 failed, 428 passed"
        )

    try:
        # Ces simulations remplacent uniquement PowerShell et la réponse du service.
        # Les lectures, le journal et la construction du corps sont ceux du CLI.
        with patch.object(jobs, "start", side_effect=logs):
            if label == "bloque":
                try:
                    engine.start(s, task)
                except Problem as ex:
                    assert str(ex).startswith("Pause"), str(ex)
                else:
                    raise AssertionError("Une boucle devait être suspendue.")
            else:
                reply = engine.start(s, task)
                assert reply == "Vérifié."
    finally:
        client.close()
    if label != "bloque":
        assert len(payloads) == len(steps) + 1

    # Le chemin Windows est constant dans les comparaisons, quelle que soit la machine.
    def normalized(body):
        return json_string(body).replace(json_string(str(root))[1:-1], "PROJET")

    bodies = list(map(normalized, payloads))
    counts = [len(enc.encode_ordinary(text)) for text in bodies] if enc else []
    last = bodies[-1]
    return {
        "case": label,
        "requests": len(bodies),
        "utf8": sum(len(b.encode()) for b in bodies),
        "proxy_tokens": sum(counts) if counts else None,
        "peak_tokens": max(counts, default=None),
        "preserved": {
            "initial_request": "ref_client" in last if history > 0 else None,
            "recent_turn": f"Résultat {history - 1} correct." in last if history > 0 else None,
            "test_failure": "reference_mismatch" in last
            if any(step["name"] == "run_shell" for step in steps)
            else None,
            "source_marker": ("def account_signature" if label == "sources" else "COEFFICIENT_UNIQUE")
            in last
            if any(step["name"] == "read_file" for step in steps)
            else None,
        },
    }


def main():
    enc = None
    if "--tokens" in sys.argv:
        import tiktoken

        enc = tiktoken.get_encoding("o200k_base")
    profile = "eco" if "--eco" in sys.argv else "balanced"
    with tempfile.TemporaryDirectory(prefix="asclii-bench-") as directory:
        root = Path(directory) / "demo"
        root.mkdir()
        (root / "calcul.py").write_text(
            "COEFFICIENT_UNIQUE = 1.25\n"
            + "".join(f"def calc_{i}(x):\n    return x * {i} + 42\n\n" for i in range(110)),
            encoding="utf-8",
        )
        read = action("read_file", path="calcul.py", start=1, count=330)
        search = action("search", query="COEFFICIENT_UNIQUE", pattern="*.py")
        shell = action("run_shell", command="python -m pytest -q", timeout=8)
        steps = [
            read,
            search,
            read,
            shell,
            action("list_files", folder=".", pattern="*"),
            read,
            action("edit_file", path="calcul.py", old_text="1.25", new_text="1.50", replace_all=False),
            read,
            search,
            shell,
            read,
            action("search", query="calc_73", pattern="*.py"),
        ]
        cases = [
            ("salutation", {"task": "Salut"}),
            ("code", {"task": "Ajoute un test de calcul."}),
            ("histoire", {"task": "Quelle contrainte CSV faut-il conserver ?", "history": 75}),
            ("outils", {"task": "Vérifie le calcul et corrige le coefficient.", "steps": steps}),
            (
                "suite",
                {"task": "Vérifie le calcul et corrige le coefficient.", "history": 75, "steps": steps},
            ),
        ]
        results = []
        for name, options in cases:
            if name == "suite":
                path = root / "calcul.py"
                path.write_text(path.read_text(encoding="utf-8").replace("1.50", "1.25"), encoding="utf-8")
            results.append(measure(name, root, Path(directory) / name, profile=profile, enc=enc, **options))
        repeated = [action("search", query="ABSENT", pattern="*.py") for _ in range(55)]
        results.append(
            measure(
                "bloque",
                root,
                Path(directory) / "blocked",
                task="Trouve ABSENT",
                steps=repeated,
                profile=profile,
                enc=enc,
            )
        )
        # Série témoin sans fichiers répétés, sans journal synthétique et sans historique.
        folder = Path(
            os.environ.get("ASCLII_BENCH_FIXTURE") or Path(__file__).resolve().parents[1] / "src" / "asclii"
        )
        repo = Path(directory) / "repo"
        repo.mkdir()
        sources = [
            "application.py",
            "engine.py",
            "provider.py",
            "state.py",
            "tools.py",
            "context.py",
            "models.py",
            "workspace.py",
        ]
        import hashlib

        digest = hashlib.sha256()
        for filename in sources:
            raw = (folder / filename).read_bytes()
            (repo / filename).write_bytes(raw)
            digest.update(raw)
        task = "Cartographie le chemin entre la saisie et le fournisseur. Indique les contrôles d’accès."
        inspect = [
            action("list_files", folder=".", pattern="*.py"),
            action("search", query="pending", pattern="*.py"),
            *[action("read_file", path=name, start=1, count=100) for name in sources],
            action("search", query="permission", pattern="*.py"),
        ]
        results.append(
            measure(
                "sources",
                repo,
                Path(directory) / "sources",
                task=task,
                steps=inspect,
                profile=profile,
                enc=enc,
            )
        )
        print(
            json.dumps(
                {
                    "fixture": digest.hexdigest(),
                    "version": __version__,
                    "profile": profile,
                    "encoding": enc.name if enc else None,
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
