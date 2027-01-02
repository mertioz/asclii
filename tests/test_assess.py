"""Contrôles de la campagne d’évaluation adverse : périmètre, griefs et revérification."""

import io
import json

import pytest
from rich.console import Console

from asclii import assess
from asclii.application import App
from asclii.common import Problem
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), width=145))
    app = App(env.store, ui, env.s, permission="full", client=env.client)
    yield app
    app.close()


def state(app):
    return json.loads(app.execute("/assess status"))


def names(app, role=None, **kwargs):
    return {tool["name"] for tool in app.toolbox(role, **kwargs).specs}


def call(tool, idx=1, **args):
    return {
        "type": "function_call",
        "call_id": f"id_{idx}",
        "name": tool,
        "arguments": json.dumps(args),
    }


def reply(*items):
    return {
        "id": "resp_A",
        "status": "completed",
        "usage": {"input_tokens": 100, "output_tokens": 20},
        "output": list(
            items
            or (
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "Vérifié"}],
                },
            )
        ),
    }


def test_scope_grades_and_retest(app, env):
    (env.root / "preuve.txt").write_text("journal de session")
    app.execute("/assess open Prouver l’accès au service local")
    app.execute("/assess allow service.local")

    # Hors périmètre : renseignement conservé, jamais un grief.
    app.execute("/assess note autre.local ok Contact établi")
    with pytest.raises(Problem):
        app.execute("/assess issue autre.local exposition prouve Accès anonyme o1")

    # Constat négatif sans acteur ni méthode : avertissement, pas de généralisation.
    app.execute("/assess note service.local negative Page de connexion")
    assert state(app)["observations"][1]["warning"].startswith("Constat négatif sans acteur")

    # Grief prouvé sans témoin reproductible : ramené à indice.
    app.execute("/assess note service.local ok Jeton reflété dans l’en-tête")
    app.execute("/assess issue service.local exposition prouve Reflet de jeton o3")
    data = state(app)
    assert data["issues"][0]["id"] == "g1" and data["issues"][0]["grade"] == "indice"
    assert data["issues"][0]["notes"][0].endswith("grief ramené à indice.")

    # Même énoncé : fusion, pas de doublon ; un témoin reproductible élève le niveau.
    app.execute("/assess note service.local ok Jeton reflété avec preuve --witness preuve.txt")
    app.execute("/assess issue service.local exposition prouve Reflet de jeton o4")
    data = state(app)
    assert len(data["issues"]) == 1
    assert data["issues"][0]["grade"] == "prouve"
    assert data["issues"][0]["witness"] == ["o3", "o4"]

    # Objectif non étayé tant que le grief n’est pas revérifié.
    with pytest.raises(Problem):
        app.execute("/assess attest a1 g1")
    app.execute("/assess retest g1")
    assert state(app)["issues"][0]["state"] == "confirmed"
    app.execute("/assess attest a1 g1")
    assert state(app)["aims"][0]["proved_by"] == [1] and state(app)["settled"] is True

    # Témoin modifié : la revérification retire le grief, la piste tombe, l’objectif redevient ouvert.
    app.execute("/assess lead Vérifier le cache HTTP --option o4,g1")
    (env.root / "preuve.txt").write_text("journal modifié")
    app.execute("/assess retest g1")
    data = state(app)
    assert data["issues"][0]["state"] == "retracted"
    assert data["leads"][0]["state"] == "dropped"
    assert data["aims"][0]["proved_by"] == [] and data["settled"] is False
    with pytest.raises(Problem):
        app.execute("/assess attest a1 g1")
    with pytest.raises(Problem):
        app.execute("/assess lead Suite sans base --option g1")

    # Campagne scellée : constats figés, griefs toujours ouverts.
    app.execute("/assess seal")
    with pytest.raises(Problem):
        app.execute("/assess note service.local ok Nouveau constat")
    app.execute("/assess retract g1 motif de test")
    app.execute("/assess export rapport.json")
    assert json.loads(env.ws.read("rapport.json"))["sealed"]
    with pytest.raises(Problem):
        app.execute("/assess export rapport.json")


def test_readonly_and_missing_campaign(app, env):
    with pytest.raises(Problem):
        app.execute("/assess status")
    app.permission = "read"
    with pytest.raises(Problem):
        app.execute("/assess open Objectif")
    assert not env.requests


def test_campaign_tools(app, env):
    from asclii import assess

    assert set(assess.TOOLS) <= app.toolbox().index.keys()
    app.execute("/assess open Prouver l’exposition")
    app.execute("/assess allow cible.local")
    home, ws = app.store.home, app.ws
    assess.invoke(
        ws,
        home,
        "note_observation",
        {
            "target": "cible.local",
            "outcome": "ok",
            "detail": "Clé exposée dans la réponse",
            "witness": "",
            "actor": "",
            "method": "",
        },
    )
    assess.invoke(
        ws,
        home,
        "file_issue",
        {
            "target": "cible.local",
            "kind": "exposition",
            "grade": "indice",
            "claim": "Clé exposée sans authentification",
            "witnesses": "o1",
        },
    )
    assert assess.invoke(ws, home, "retest_issue", {"issue": "g1"})["state"] == "open"
    with pytest.raises(Problem):
        assess.invoke(ws, home, "attest_aim", {"aim": "a1", "issues": "g1"})
    assert state(app)["settled"] is False


def test_shortcuts_frame_and_conclude_the_campaign(app, env):
    # Un seul geste : l’objectif et son périmètre, sans verbe.
    app.execute("/assess Prouver l’accès au service local | service.local · !autre.local")
    data = state(app)
    assert data["aims"][0]["text"] == "Prouver l’accès au service local"
    scope = data["scope"]
    assert scope["allow"] == ["service.local"] and scope["deny"] == ["autre.local"]

    # Sans argument, la commande rend l’état de la campagne.
    assert json.loads(app.execute("/assess"))["aims"]

    # Une piste cite ses constats sans option ; un grief aussi.
    (env.root / "journal.txt").write_text("trace")
    app.execute("/assess note service.local ok Jeton reflété --witness journal.txt")
    app.execute("/assess issue service.local exposition prouve Reflet de jeton o1")
    app.execute("/assess lead Vérifier le cache o1,g1")
    data = state(app)
    assert data["leads"][0]["parents"] == ["o1", "g1"]

    # Sans référence, l’objectif est étayé par tous les griefs confirmés.
    app.execute("/assess retest g1")
    app.execute("/assess attest")
    data = state(app)
    assert data["aims"][0]["proved_by"] == [1] and data["settled"] is True


def test_redteam_command_frames_the_campaign_before_delegating(app, env, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda *_: True)
    env.replies.extend([reply(), reply()])
    app.execute("/redteaming Prouver l’accès au service local | service.local · !autre.local")
    assert app.s.agent == "redteaming"
    data = state(app)
    assert data["aims"][0]["text"] == "Prouver l’accès au service local"
    assert "service.local" in json.dumps(data["scope"]) and "autre.local" in json.dumps(data["scope"])


def test_redteam_profile_leads_the_campaign_and_delegates(app):
    app.execute("/redteam")
    assert app.s.agent == "redteaming"
    assert "delegate" in names(app)
    assert {"set_aim", "file_issue", "retest_issue", "attest_aim"} <= names(app)
    assert "delegate" not in names(app, "explore")
    assert "file_issue" not in names(app, "explore")


def test_delegated_analysis_records_observations_and_leads(app):
    child = names(app, "explore", read_only=True, delegate=False)
    assert {"campaign_state", "note_observation", "open_lead"} <= child
    assert not {"set_aim", "allow_target", "file_issue", "attest_aim", "retest_issue"} & child
    assert "note_observation" not in names(app, "explore")


def test_delegated_analysis_fills_the_campaign(app, env, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda *_: True)
    app.execute("/assess open Prouver l’accès au service local")
    app.execute("/assess allow service.local")
    env.replies.extend(
        [
            reply(call("delegate", 1, agent="explore", task="Analyse le cache HTTP", name="cache")),
            reply(
                call(
                    "note_observation",
                    2,
                    target="service.local",
                    outcome="ok",
                    detail="Cache HTTP renvoie la réponse d’un autre compte",
                    witness="",
                    actor="compte de test",
                    method="curl 8.5",
                )
            ),
            reply(),
            reply(),
        ]
    )
    app.execute("/redteam")
    app.ask("Cherche une faille dans le périmètre")

    child = json.loads(env.requests[1].content)["tools"]
    offered = {tool["name"] for tool in child}
    assert {"campaign_state", "note_observation", "open_lead"} <= offered
    assert not {"set_aim", "file_issue", "attest_aim"} & offered

    data = state(app)
    assert data["observations"][0]["detail"].startswith("Cache HTTP")
    assert data["observations"][0]["scope"] == "allow"
    assert not data["issues"]


def test_delegated_analysis_writes_without_a_second_confirmation(app, env, monkeypatch):
    prompts = []
    monkeypatch.setattr(app.ui, "confirm", lambda text: prompts.append(str(text)) or True)
    app.permission = "ask"
    app.execute("/assess open Prouver l’accès au service local")
    app.execute("/assess allow service.local")
    env.replies.extend(
        [
            reply(call("delegate", 1, agent="explore", task="Analyse le cache HTTP", name="cache")),
            reply(
                call(
                    "note_observation",
                    2,
                    target="service.local",
                    outcome="ok",
                    detail="En-tête reflété",
                    witness="",
                    actor="compte de test",
                    method="curl 8.5",
                )
            ),
            reply(),
            reply(),
        ]
    )
    app.execute("/redteam")
    app.ask("Cherche une faille dans le périmètre")
    assert len(prompts) == 1 and "facturation distincte" in prompts[0]
    assert state(app)["observations"][0]["detail"] == "En-tête reflété"


def test_delegated_child_keeps_the_name_given_by_the_parent(app, env, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda *_: True)
    env.replies.extend(
        [
            reply(call("delegate", 1, agent="explore", task="Analyse le cache HTTP", name="cache")),
            reply(),
            reply(),
        ]
    )
    app.execute("/redteam")
    app.ask("Cherche une faille dans le périmètre")
    (child_id,) = app.s.child_usage
    assert app.store.get(child_id).name == "cache"


def test_campaign_verbs_are_explained_and_recalled(env):
    screen = io.StringIO()
    ui = UI(env.store.config, interactive=False, console=Console(file=screen, width=145))
    app = App(env.store, ui, env.s, permission="full", client=env.client)
    try:
        # Chaque commande de campagne rappelle ce que font les verbes.
        app.execute("/assess open Prouver l’exposition")
        assert "cadrer la campagne" in screen.getvalue()
        assert "revérifier un grief" in screen.getvalue()

        # /help assess détaille les sous-commandes.
        screen.seek(0)
        screen.truncate()
        app.execute("/help assess")
        text = screen.getvalue()
        assert all(usage in text for usage, _ in assess.GUIDE)

        # /help assess <verbe> ne garde que ce verbe.
        screen.seek(0)
        screen.truncate()
        app.execute("/help assess retest")
        text = screen.getvalue()
        assert "revérifier un grief" in text and "cadrer la campagne" not in text

        # Le cadrage par /redteaming rappelle aussi les verbes.
        screen.seek(0)
        screen.truncate()
        env.replies.append(reply())
        app.execute("/redteaming Prouver l’accès | service.local")
        assert "cadrer la campagne" in screen.getvalue()
    finally:
        app.close()
