from __future__ import annotations

import io
import json
import re

import httpx
import pytest
from rich.console import Console

from asclii.application import App
from asclii.common import ASTRA, Problem
from asclii.efficiency import fold_plain_batches, history_window, policy
from asclii.results import reduce_result, saved_page
from asclii.ui import UI


def finished(*items, rid="resp_A", input_count=100, output_count=20):
    return {
        "id": rid,
        "status": "completed",
        "usage": {"input_tokens": input_count, "output_tokens": output_count},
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


def fn(name, idx=1, **args):
    return {"type": "function_call", "call_id": f"id_{idx}", "name": name, "arguments": json.dumps(args)}


def get(env, i=-1):
    return json.loads(env.requests[i].content)


def turns(n):
    rows = [
        {
            "user": f"Question {i} : adapte le programme.",
            "assistant": "Détail de test.\n" * 80 + f"\nBilan pour {i}",
            "steps": [],
        }
        for i in range(n)
    ]
    rows[0]["user"] = "Ne modifie jamais la colonne code_client et préserve le format CSV."
    rows[4]["assistant"] = "Référence XJ_38421. La valeur de remplacement est VERT_342."
    rows[7]["user"] = "Contrainte prioritaire : toujours vérifier le numéro fournisseur."
    return rows


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), color_system=None))
    a = App(env.store, ui, env.s, permission="auto", client=env.client)
    yield a
    a.close()


def test_small_still_calls_real_model_once_without_workspace(env, app):
    (env.root / "AGENTS.md").write_text("PRIVATE PROJECT CONTEXT " * 130)
    env.s.turns = turns(80)
    env.replies.append(finished())
    assert app.execute("Bonjour !") == "Vérifié"
    req = get(env)
    assert req["model"] == ASTRA and req["reasoning"]["effort"] == "low"
    assert len(env.requests) == 1 and "tools" not in req and len(env.requests[0].content) < 600
    assert "PRIVATE PROJECT" not in str(req)
    assert "code_client" not in str(req)


def test_never_reduce_a_greeting_with_a_task(env):
    for text in [
        "Bonjour, efface le fichier de test",
        "Merci de me montrer le code",
        "salut @main.py",
        "salut\nrépare ceci",
    ]:
        obj = env.engine.prepare(env.s, text)
        assert not obj["light"] and obj["tools"]
    env.s.persistent = True
    assert not env.engine.prepare(env.s, "Salut")["light"]


def test_no_tools_means_no_execution_even_for_malformed_response(env, app):
    env.replies.extend([finished(fn("write_file", path="blocked", content="no")), finished()])
    app.execute("/quick Peux-tu définir un tuple ?")
    assert not (env.root / "blocked").exists()
    assert "tools" not in get(env, 0)
    assert "non autorisé" in get(env)["input"][-1]["output"]


def test_context_preview_never_needs_credentials(env, app):
    env.client.key = ""
    env.s.turns = turns(75)
    for line in (
        "/context",
        "/context salut",
        "/context Analyse la fonction.",
        "/usage",
        "/usage all",
        "/usage project",
        "/cost last",
        "/eco status",
        "/budget",
        "/recap",
        "/compact",
        "/compact local",
    ):
        app.execute(line)
    assert not env.requests
    assert "code_client" in env.s.summary and "numéro fournisseur" in env.s.summary
    assert "Bilan pour 74" in env.s.summary
    assert len(env.s.turns) == 75 and env.s.compacted == 75


@pytest.mark.parametrize("size", [4000, 8000, 16000, 32000, 110000])
def test_local_history_bound_and_stable_prefix(env, size):
    env.s.turns = turns(250)
    h = history_window(env.s, size)
    assert h.condensed and h.size <= size
    important = str(h.messages)
    assert (
        "code_client" in important and "numéro fournisseur" in important and "Bilan pour 249" in important
    )
    original = list(env.s.turns)
    env.s.turns.append({"user": "court", "assistant": "OK"})
    recent = history_window(env.s, size)
    if h.condensed == recent.condensed:
        assert recent.messages[: len(h.messages)] == h.messages
    assert env.s.turns[:-1] == original


def test_local_recall_brings_back_older_reference(env):
    env.s.turns = turns(250)
    prompt = env.engine.prepare(env.s, "Retrouve XJ_38421.")
    assert "VERT_342" in str(prompt["items"][-1])
    assert len(str(prompt["items"])) < 39000
    assert not env.requests


def test_project_prefix_cacheable_and_call_order_preserved(env):
    (env.root / "AGENTS.md").write_text("Règle partagée", "utf-8")
    reason = {"type": "reasoning", "encrypted_content": "opaque"}
    cmd = fn("list_files", folder=".", pattern="*")
    env.replies.extend([finished(reason, cmd), finished()])
    env.engine.start(env.s, "Analyse les sources")
    req, follow = get(env, 0), get(env, 1)
    assert "instructions" not in req
    assert req["input"][0]["role"] == "developer"
    assert "Règle partagée" in req["input"][0]["content"]
    assert follow["input"][:-1] == req["input"] + [reason, cmd]
    assert req["tools"] == follow["tools"]
    assert req["context_management"] == [{"type": "compaction", "compact_threshold": 96000}]
    assert req["store"] is False
    assert "prompt_cache_options" not in req
    assert all("cache" not in str(r.url) for r in env.requests)


def test_compaction_replays_only_after_latest_checkpoint(env):
    checkpoint = {"type": "compaction", "id": "cmp_1", "encrypted_content": "compact"}
    setting = {"type": "configuration_update", "reasoning": {"effort": "medium"}}
    cmd = fn("list_files", folder=".", pattern="*")
    env.replies.extend(
        [finished({"type": "reasoning", "encrypted_content": "omit"}, checkpoint, setting, cmd), finished()]
    )
    env.engine.start(env.s, "Analyse les fichiers")
    assert get(env)["input"][:-1] == [checkpoint, setting, cmd]
    assert env.s.savings["compactions"] == 1
    assert len(env.requests) == 2 and all(r.url.path == "/v1/responses" for r in env.requests)


def test_remote_compaction_and_expired_reference(env):
    env.s.persistent = True
    ck = {"type": "compaction", "encrypted_content": "opaque"}
    deadline = {"type": "reasoning_deadline", "reason": "activated", "deadline": "2031-02-01T10:00:00Z"}
    cmd = fn("list_files", folder=".", pattern="*")
    env.replies.extend(
        [
            finished(ck, deadline, cmd),
            httpx.Response(400, json={"error": {"code": "previous_response_not_found"}}),
            finished(),
        ]
    )
    env.engine.start(env.s, "Analyse le dépôt")
    assert len(get(env, 1)["input"]) == 1
    assert "instructions" not in get(env, 1)
    assert get(env, 2)["input"][:-1] == [ck, deadline, cmd]
    assert all({"type": "clock"} in json.loads(r.content)["tools"] for r in env.requests)


def test_large_log_contains_failure_and_retrievable_middle(env):
    p = {"count": 1}
    raw = (
        "PID 10 · code 1\n"
        + "".join(f"entry {i}\n" for i in range(2200))
        + "AssertionError: message prioritaire\n"
        + "".join(f"value {i}\n" for i in range(2200))
        + "1 failed"
    )
    cmd = fn("run_shell", command="pytest", timeout=10)
    snippet = reduce_result(p, cmd, raw, policy(env.store.config, ASTRA), 7000)
    assert "message prioritaire" in snippet and "1 failed" in snippet and "code 1" in snippet
    assert len(snippet) <= 5200 and "read_saved_output" in snippet
    key = next(iter(p["saved_outputs"]))
    page = saved_page(p, {"ref": key, "offset": raw.index("entry 1700")}, 4000)
    assert "entry 1700" in page
    assert len(page) <= 4000
    with pytest.raises(Problem):
        saved_page(p, {"ref": "bad", "offset": 0}, 4000)


def test_file_changed_and_repeated_outputs(env):
    path = env.root / "data.py"
    path.write_text("a = 1\n" * 180)
    cmds = [fn("read_file", i, path=path.name, start=1, count=300) for i in range(3)]

    def switch(req):
        path.write_text("b = 2\n" * 180)
        return httpx.Response(200, json=finished(cmds[2]))

    env.replies.extend([finished(cmds[0]), finished(cmds[1]), switch, finished()])
    env.engine.start(env.s, "Observe")
    assert "a = 1" in get(env, 1)["input"][-1]["output"]
    assert "inchangé" in get(env, 2)["input"][-1]["output"]
    assert "b = 2" in get(env, 3)["input"][-1]["output"]
    assert env.s.savings["duplicate_results"] == 1


def test_page_lookup_in_engine_without_relaunching_process(env, monkeypatch):
    record = []

    def cmd(*args, **kwargs):
        record.append("process")
        return "PID 123 · code 1\n" + "ligne\n" * 2000 + "INFORMATION_SUPPLEMENTAIRE\n" + "suite\n" * 2000

    monkeypatch.setattr(env.jobs, "start", cmd)
    env.box.permission = "full"

    def paginate(req):
        short = json.loads(req.content)["input"][-1]["output"]
        ref = re.search(r"ref='(\w+)'", short)[1]
        return httpx.Response(200, json=finished(fn("read_saved_output", 2, ref=ref, offset=11300)))

    env.replies.extend([finished(fn("run_shell", command="test", timeout=7)), paginate, finished()])
    env.engine.start(env.s, "lance le test")
    assert len(record) == 1 and "INFORMATION_SUPPLEMENTAIRE" in get(env)["input"][-1]["output"]
    assert not env.s.pending


def test_guard_against_three_repeated_unproductive_rounds(env, app):
    env.replies.extend([finished(fn("list_files", i, folder=".", pattern="*")) for i in range(3)])
    with pytest.raises(Problem, match="trois cycles"):
        app.ask("Analyse")
    assert len(env.requests) == 3 and env.s.pending["stage"] == "send"
    env.replies.append(finished())
    assert app.execute("/continue") == "Vérifié"
    assert len(env.requests) == 4


def test_attachment_grants_read_only_for_identical_full_text(env, app):
    path = env.root / "a.txt"
    path.write_text("avant")
    app.execute("/mention a.txt")
    env.replies.extend(
        [
            finished(
                fn("edit_file", path=path.name, old_text="avant", new_text="après", replace_all=False)
            ),
            finished(),
        ]
    )
    app.execute("Modifie @a.txt")
    assert env.ws.read("a.txt") == "après"
    content = get(env, 0)["input"][-1]["content"]
    assert sum(part["text"].endswith("\navant") for part in content) == 1
    app.execute("/mention a.txt")
    path.write_text("nouvelle")
    env.replies.extend([finished(fn("write_file", 2, path=path.name, content="incorrect")), finished()])
    app.execute("Modifie le document")
    assert env.ws.read("a.txt") == "nouvelle"
    assert "Lis d’abord" in get(env)["input"][-1]["output"]


def test_legacy_reduction_keeps_tool_results_paired():
    p = {
        "chat": True,
        "model": "gpt-audio-1.5",
        "options": {},
        "base_count": 2,
        "policy": {"economy": True},
        "items": [{"role": "system", "content": "instructions"}, {"role": "user", "content": "objectif"}],
    }
    for i in range(22):
        p["items"].extend(
            [
                {"role": "assistant", "tool_calls": [{"id": i, "function": {"name": "tester"}}]},
                {"role": "tool", "tool_call_id": i, "content": f"phase {i}" + "Z" * 5200},
            ]
        )
        fold_plain_batches(p)
    assert p["local_folds"] >= 1 and len(str(p["items"])) < 66000
    assert p["items"][1]["content"] == "objectif"
    assert p["items"][-1]["tool_call_id"] == 21
    for i, item in enumerate(p["items"]):
        if item.get("role") == "tool":
            assert p["items"][i - 1]["tool_calls"][0]["id"] == item["tool_call_id"]


def test_cache_catalog_ttl(app, env):
    env.replies.extend([{"data": [{"id": "a"}]}, {"data": [{"id": "b"}]}])
    for command in ["/models", "/models", "/models search a", "/models list"]:
        app.execute(command)
    assert len(env.requests) == 1
    app.execute("/models refresh")
    assert len(env.requests) == 2 and "b" in app.models_seen


def test_quick_is_an_isolated_request_not_a_cold_cache_write(env, app):
    env.replies.extend([finished(), finished(), finished()])
    app.ask("PREVIOUS_CONTEXT")
    app.execute("/quick QUESTION_PONCTUELLE")
    isolated = get(env, 1)
    assert isolated["prompt_cache_options"] == {"mode": "explicit"}
    assert "PREVIOUS_CONTEXT" not in str(isolated)
    assert "tools" not in isolated
    app.ask("retour au contexte précédent")
    assert "PREVIOUS_CONTEXT" in str(get(env)) and "QUESTION_PONCTUELLE" not in str(get(env))
    assert len(env.s.turns) == 3
    app.execute("/compact")
    assert "QUESTION_PONCTUELLE" not in env.s.summary


def test_eco_attachment_retrieval_and_safe_revalidation(env, app):
    path = env.root / "rapport.txt"
    path.write_text(
        "titre\n"
        + "ligne n°1\n" * 4500
        + "\nrecherche_precision: valide\n"
        + "ligne n°2\n" * 4500
        + "\nfin",
        encoding="utf-8",
    )
    app.execute("/eco on")

    def check(req):
        value = json.loads(req.content)["input"][-1]["content"][-1]["text"]
        assert len(value) < 14000
        assert "titre" in value and "fin" in value and "recherche_precision" in value
        ref = re.search(r"ref='(\w+)'", value)[1]
        return httpx.Response(200, json=finished(fn("read_saved_output", 1, ref=ref, offset=27000)))

    env.replies.extend(
        [check, finished(fn("write_file", 2, path="rapport.txt", content="tronqué")), finished()]
    )
    app.ask("Retrouve recherche_precision dans @rapport.txt")
    assert "ligne n°1" in get(env, 1)["input"][-1]["output"]
    assert "Lis d’abord" in get(env, 2)["input"][-1]["output"]
    assert "recherche_precision" in env.ws.read("rapport.txt")
    assert app.s.savings["chars_saved"] > 60000


def test_balanced_keeps_explicit_attachment_and_no_duplicate_agents(env, app):
    file = env.root / "AGENTS.md"
    file.write_text("REMARQUE_PERSISTANTE_4242", encoding="utf-8")
    large = env.root / "example.txt"
    large.write_text("a" * 24000 + "IN_THE_MIDDLE" + "b" * 23000, encoding="utf-8")
    env.replies.append(finished())
    app.execute("Inspecte @example.txt et @AGENTS.md")
    req = get(env)
    assert "IN_THE_MIDDLE" in str(req)
    assert str(req).count("REMARQUE_PERSISTANTE_4242") == 1


def test_explicit_summary_once_with_no_extra_tools(env, app):
    env.s.turns = turns(40)
    env.replies.append(finished())
    app.execute("/compact ai")
    app.execute("/compact ai")
    assert len(env.requests) == 1 and "tools" not in get(env)
    assert "code_client" in str(get(env))


def test_goal_not_duplicated_and_compact_question_not_lossy(env, app):
    env.replies.append(finished())
    app.execute("/goal Termine la mission IMMUTABLE_726 en vérifiant les tests")
    assert str(get(env)).count("IMMUTABLE_726") == 1


def test_resume_old_pending_requires_explicit_consent(env, app, monkeypatch):
    from asclii.engine import account_signature

    env.s.pending = {
        "model": ASTRA,
        "stage": "submitting",
        "account": account_signature(env.client),
        "count": 0,
        "started": "2026-01-01",
        "chat": False,
        "user": "question",
        "agent": "code",
        "tools": [],
        "instructions": "Ancienne consigne",
        "items": [{"role": "user", "content": "question"}],
        "executed": {},
        "steps": [],
        "changes": [],
        "options": {"fast": False, "persistent": False, "remote": False},
    }
    env.store.save(env.s)
    app.switch_session(env.store.get(env.s.id))
    with pytest.raises(Problem, match="suspendu"):
        app.execute("/continue")
    assert env.requests == []
    assert env.store.get(env.s.id).pending["stage"] == "submitting"
    monkeypatch.setattr(app.ui, "confirm", lambda *_: True)
    env.replies.append(finished())
    app.execute("/continue")
    assert len(env.requests) == 1
    assert get(env)["instructions"] == "Ancienne consigne"


def test_anonymous_monitoring_does_not_trigger_new_charges(env, app):
    app.execute("/usage all")
    app.execute("/usage last")
    app.execute("/budget")
    app.execute("/context")
    app.execute("/eco status")
    app.execute("/window")
    app.execute("/status")
    app.execute("/animations list")
    app.execute("/themes list")
    assert not env.requests


def test_no_duplicate_delegation_in_same_batch(env, app, monkeypatch):
    monkeypatch.setattr(app.ui, "confirm", lambda *_: True)
    env.replies.extend(
        [
            finished(
                fn("delegate", 1, agent="ask", task="Une analyse"),
                fn("delegate", 2, agent="ask", task="Une analyse"),
            ),
            finished(),
            finished(),
        ]
    )
    app.execute("/orchestrator Inspecte le projet")
    assert len(env.requests) == 3 and len(app.s.child_usage) == 1
    assert app.s.usage_total()["requests"] == 3
    assert get(env)["input"][-2]["output"] == get(env)["input"][-1]["output"]


def test_no_automatic_action_after_uncertain_delivery_on_disk(env, app, monkeypatch):
    def interrupted(req):
        raise httpx.ReadTimeout("timeout", request=req)

    env.replies.append(interrupted)
    with pytest.raises(Problem):
        app.ask("Analyse")
    before = env.store.get(app.s.id)
    assert before.pending["stage"] == "submitting"
    assert len(env.requests) == 1
    app.execute("/usage all")
    assert "coût final inconnu" in app.ui.console.file.getvalue()
    assert env.store.get(app.s.id).revision == before.revision
