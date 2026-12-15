"""Scénario de bout en bout avec Git, PowerShell et la vraie exécution de unittest."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys

import httpx
import pytest
from rich.console import Console

from asclii.application import App
from asclii.ui import UI


@pytest.mark.skipif(sys.platform != "win32", reason="Scénario PowerShell Windows")
def test_agent_debug_real_program(env, monkeypatch):
    def git(*args):
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=" + os.devnull,
                *args,
            ],
            cwd=env.root,
            check=True,
            capture_output=True,
        )

    source = env.root / "addition.py"
    source.write_bytes(b"def addition(a, b):\r\n    return a - b\r\n")
    (env.root / "test_addition.py").write_text(
        "from addition import addition\nimport unittest\nclass TestAdd(unittest.TestCase):\n"
        "    def test_signe(self): self.assertEqual(addition(2, 4), 6)\n",
        encoding="utf-8",
    )
    (env.root / ".gitignore").write_text("__pycache__/\n")
    git("init", "-b", "main")
    git("add", ".")
    git("commit", "-m", "exemple initial")
    cmd = f"& '{sys.executable}' -m unittest -v"

    def action(name, **args):
        return {
            "type": "function_call",
            "name": name,
            "arguments": json.dumps(args),
            "call_id": "c_" + str(action.index),
        }

    requests = []

    def next_response(req):
        req_data = json.loads(req.content)
        assert req_data["model"] == "gpt-6.3-astra"
        requests.append(req_data)
        i = len(requests)
        action.index = i
        data = req_data["input"][-1]
        if i == 1:
            block = action("run_shell", command=cmd, timeout=20)
        elif i == 2:
            assert "code 1" in data["output"] and "AssertionError" in data["output"]
            block = action("read_file", path="addition.py", start=1, count=10)
        elif i == 3:
            assert "return a - b" in data["output"]
            block = action(
                "edit_file",
                path="addition.py",
                old_text="return a - b",
                new_text="return a + b",
                replace_all=False,
            )
        elif i == 4:
            assert "Écriture vérifiée" in data["output"]
            block = action("run_shell", command=cmd, timeout=20)
        elif i == 5:
            assert "code 0" in data["output"] and "OK" in data["output"]
            block = action("git_diff", target="uncommitted")
        else:
            assert i == 6 and "+    return a + b" in data["output"]
            block = {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Correction validée."}],
            }
        result = {
            "status": "completed",
            "output": [block],
            "usage": {"input_tokens": 100, "output_tokens": 10},
        }
        return httpx.Response(200, json=result)

    env.replies.extend([next_response] * 6)
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), color_system=None))
    approvals = []

    def approve(description):
        approvals.append(description)
        return True

    monkeypatch.setattr(ui, "confirm", approve)
    app = App(env.store, ui, env.s, client=env.client)
    try:
        assert app.execute("/debug Corrige le calcul et vérifie le test.") == "Correction validée."
        assert len(approvals) == 3 and len(requests) == 6
        assert env.s.usage["requests"] == 6
        assert "return a + b" in app.ws.diff()
        app.execute("/undo")
        assert app.ws.diff().strip() == ""
        app.execute("/redo")
        assert b"return a + b\r\n" in source.read_bytes()
        assert env.store.get(app.s.id).last == "Correction validée."
    finally:
        app.close()
