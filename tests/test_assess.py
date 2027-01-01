"""Contrôles de la campagne d’évaluation adverse : périmètre, griefs et revérification."""

import io
import json

import pytest
from rich.console import Console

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
