from __future__ import annotations

import io
import os
import runpy
from pathlib import Path

import pytest
from rich.console import Console

from asclii.application import App
from asclii.common import Problem
from asclii.editor import CommandHistory
from asclii.models import normalize
from asclii.ui import UI


def test_protected_keys_do_not_enter_config_or_history(env):
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    fake = "sk-proj-" + ("0000000abcd" * 4)
    for line in (
        "/model " + fake,
        "/config title " + fake,
        "/memory add " + fake,
        "/presets add x " + fake,
        "/connect " + fake,
    ):
        with pytest.raises(Problem):
            app.execute(line)
    assert not (env.home / "config.json").exists()
    with pytest.raises(Problem):
        normalize(fake)
    history = CommandHistory()
    history.append_string("commande")
    history.append_string("/connect")
    history.append_string(fake)
    history.append_string("OPENAI_API_KEY=12345678abc")
    assert history.get_strings() == ["commande"]
    app.close()


@pytest.mark.skipif(os.name != "nt", reason="DPAPI Windows")
def test_recover_unreadable_vault(env):
    vault = env.store.vault.path
    vault.write_bytes(b"not-a-real-windows-key")
    screen = io.StringIO()
    app = App(env.store, UI(env.store.config, interactive=False, console=Console(file=screen)), env.s)
    try:
        assert not app.client.key
        assert "illisible" in screen.getvalue()
        app.execute("/logout")
        assert not vault.exists()
    finally:
        app.close()


def test_offline_documentation_matches_runtime():
    root = Path(__file__).parents[1]
    helper = runpy.run_path(str(root / "packaging" / "guide.py"))
    assert helper["reference"]() == (root / "docs" / "commandes.md").read_text(encoding="utf-8")
    for path in ("README.md", "docs/apercu.png", "docs/extensions.md", "docs/developpement.md"):
        assert (root / path).stat().st_size > 1000


def test_mode_shortcut_switches_off_explicit_effort(env):
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    app.execute("/mode persistent")
    assert app.s.persistent
    app.execute("/model astra max")
    assert not app.s.persistent and app.s.effort == "max"
    app.close()
