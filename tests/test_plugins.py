"""Parcours terminal, fournisseurs simulés, scripts exécutés localement."""

import io
import json
import sys
import zipfile

import pytest
from prompt_toolkit.document import Document
from rich.console import Console

from asclii import main
from asclii.application import App
from asclii.common import Problem
from asclii.editor import Suggestions, plugin_hint
from asclii.plugins import draft_path
from asclii.state import Settings
from asclii.ui import UI


@pytest.fixture
def app(env):
    buffer = io.StringIO()
    ui = UI(env.store.config, interactive=False, console=Console(file=buffer, width=160, color_system=None))
    app = App(env.store, ui, env.s, permission="full", client=env.client)
    app.buffer = buffer
    yield app
    app.close()


def result(*calls, text=""):
    return {"id": "resp_plugin", "status": "completed", "output": list(calls), "output_text": text}


def tool(action, cid, **params):
    return {"type": "function_call", "name": action, "call_id": cid, "arguments": json.dumps(params)}


def write(path, content):
    return tool("write_file", path, path=path, content=content)


def install(name="stats", cid="install"):
    return tool("install_plugin", cid, name=name)


def body(env, n=0):
    return json.loads(env.requests[n].content)


def test_build_active_model_without_instructions(app, env, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "local-test-deepseek")
    app.execute("/model flash high")
    env.replies.extend(
        [
            result(
                write("commands/bilan.md", "Analyse $ARGUMENTS avec $PLUGIN_DIR"),
                write("skills/stats/SKILL.md", "Somme"),
                write("agents/comptable.md", "Compte"),
                install(),
            ),
            result(text="Utilise /bilan"),
            result(text="Analyse faite"),
        ]
    )
    assert app.execute("/plugins add Crée un bilan") == "Utilise /bilan"
    assert body(env)["model"] == app.s.model
    assert "deepseek" in str(env.requests[0].url)
    assert "--i" not in body(env)["input"][-1]["content"]
    assert "install_plugin" in str(body(env)["tools"])
    assert "Plugin installé" in str(body(env, 1))
    assert app.s.turns[-1]["changes"] == []
    assert not list(env.root.iterdir())
    assert Settings.load(env.home).enabled_plugins == ["stats"]
    assert "stats" in app.ext.skills and "comptable" in app.ext.agents
    app.execute("/reload")
    app.execute("/bilan janvier")
    assert "Analyse janvier avec " + str(env.home / "plugins/stats") in body(env, 2)["input"][-1]["content"]
    assert "install_plugin" not in str(body(env, 2)["tools"])
    app.execute("/agent comptable")
    app.execute("/plugins disable stats")
    assert app.s.agent == "code" and "bilan" not in app.ext.commands


def test_folder_instructions_and_native_command(app, env):
    folder = env.root / "outil tiers"
    folder.mkdir()
    script = folder / "action.py"
    script.write_text("import sys, os\nprint(os.getcwd(), len(sys.argv), sys.argv[1])")
    manifest = {"commands": {"echo-test": [sys.executable, "$PLUGIN_DIR/action.py", "$ARGUMENTS"]}}
    env.replies.extend(
        [
            result(
                tool("read_file", "read", path="action.py", start=1, count=10),
                write("asclii.json", json.dumps(manifest)),
                install(),
            ),
            result(text="fait"),
        ]
    )
    app.execute('/plugins add @"outil tiers" --i Utilise /echo-test et garde les espaces')
    assert "Utilise /echo-test et garde les espaces" in str(body(env))
    assert "print(os.getcwd()" in str(body(env, 1))
    assert not (folder / "asclii.json").exists()
    script.unlink()
    arg = "deux mots ; $HOME"
    assert f"{env.root} 2 {arg}" in app.execute("/echo-test " + arg)
    assert len(env.requests) == 2
    env.replies.extend(
        [
            result(tool("run_plugin", "run", command="echo-test", arguments="texte de test")),
            result(text="OK"),
        ]
    )
    app.ask("Appelle le plugin et décris le résultat")
    assert "run_plugin" in str(body(env, 2)["tools"])
    assert "2 texte de test" in str(body(env, 3))
    app.execute("/plugins disable stats")
    assert "run_plugin" not in app.toolbox().index
    app.execute("/plugins enable stats")
    assert "code 0" in app.execute("/echo-test")
    app.permission = "read"
    with pytest.raises(Problem, match="lecture seule"):
        app.execute("/echo-test test")


def test_zip_pause_resume_and_update(app, env):
    archive = env.root / "a.zip"
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("a.txt", "original")
    app.cfg.max_steps = 1
    env.replies.append(result(write("commands/hello.md", "Bonjour")))
    with pytest.raises(Problem, match="Pause"):
        app.execute("/plugins add @a.zip --i Utilise le français")
    session = env.store.get(app.s.id)
    folder = draft_path(env.home, session.pending["plugin"])
    assert (folder / "a.zip").read_bytes() == archive.read_bytes()
    app.switch_session(session)
    app.cfg.max_steps = 10
    env.replies.extend([result(install()), result(text="OK")])
    app.execute("/continue")
    assert not folder.exists() and app.ext.custom("hello", "") == "Bonjour"
    env.replies.extend(
        [
            result(
                tool("read_file", "r", path="commands/hello.md", start=1, count=5),
                write("commands/hello.md", "Salut"),
                install(),
            ),
            result(text="OK"),
        ]
    )
    app.execute("/plugins update stats --i Dis Salut")
    assert "Dis Salut" in str(body(env, 3))
    assert app.ext.custom("hello", "") == "Salut"
    assert not list((env.home / "plugin-drafts").iterdir())


def test_failed_update_keeps_previous_and_cancel_discards_draft(app, env, monkeypatch):
    env.replies.extend([result(write("commands/hello.md", "Bonjour"), install()), result(text="OK")])
    app.execute("/plugins add salutation")

    def fail(*args, **kwargs):
        raise OSError("écriture impossible")

    monkeypatch.setattr(app.cfg, "save", fail)
    env.replies.extend([result(write("commands/autre.md", "nouveau"), install()), result(text="Échec")])
    assert "Aucun plugin installé" in app.execute("/plugins update stats --i Ajoute /autre")
    assert "écriture impossible" in str(body(env, 3))
    assert "autre" not in app.ext.commands and app.ext.custom("hello", "") == "Bonjour"
    app.cfg.max_steps = 1
    env.replies.append(result(write("commands/autre.md", "nouveau")))
    with pytest.raises(Problem, match="Pause"):
        app.execute("/plugins update stats")
    app.execute("/cancel")
    assert not list((env.home / "plugin-drafts").iterdir())
    assert "autre" not in app.ext.commands


def test_plugin_discovery_and_instructions(app, env, monkeypatch):
    app.execute("/plugins")
    app.execute("/help plugins")
    assert app.buffer.getvalue().count("--i") >= 3
    assert "--i" in plugin_hint("/plugins add archive.zip")
    assert not plugin_hint("/plugins add archive.zip --i fais ceci")
    suggestions = Suggestions(app)
    assert next(suggestions.get_completions(Document("/plugins add fichier --"), None)).text == "--i "
    with pytest.raises(Problem, match="--i"):
        app.execute("/plugins add fichier --i")
    monkeypatch.setattr(
        sys, "argv", ["asclii", "/plugins", "add", "outil.zip", "--i", "inclure", "--full-auto"]
    )
    monkeypatch.setattr(main, "run", lambda args: args)
    opt = main.main()
    assert opt.words[-3:] == ["--i", "inclure", "--full-auto"] and not opt.full_auto
    assert not env.requests


def test_invalid_manifest_is_recoverable(app, env):
    env.replies.extend(
        [
            result(write("asclii.json", "{}"), install()),
            result(write("commands/alias-test.md", "Salut"), install("stats", "retry")),
            result(text="OK"),
        ]
    )
    app.execute("/plugins add https://example.org/plugin")
    assert "https://example.org/plugin" in str(body(env))
    assert "Ajoute une commande" in str(body(env, 1))
    assert "alias-test" in app.ext.commands
    (env.home / "plugins/stats/asclii.json").write_text("invalide")
    app.execute("/reload")
    assert "stats" in app.ext.errors
    app.execute("/plugins disable stats")
    assert not app.ext.errors


def test_retry_stays_in_draft_and_keeps_instructions(app, env):
    env.replies.extend(
        [
            result(text="Aucune installation"),
            result(write("commands/demo-stats.md", "Statistiques"), install()),
            result(text="OK"),
        ]
    )
    app.execute("/plugins add Une commande de test --i Utilise @scope/outil")
    app.execute("/retry")
    assert "@scope/outil" in str(body(env, 1))
    assert "install_plugin" in str(body(env, 1)["tools"])
    assert "demo-stats" in app.ext.commands
    assert not list(env.root.iterdir())
