import json

import httpx
import pytest

from asclii.common import Problem
from asclii.engine import Engine
from asclii.provider import APIError


def response(*output, rid="resp_A", status="completed"):
    return {
        "id": rid,
        "status": status,
        "output": list(output),
        "usage": {"input_tokens": 10, "output_tokens": 5, "output_tokens_details": {"reasoning_tokens": 2}},
    }


def invoke(name, cid="one", **args):
    return {"type": "function_call", "call_id": cid, "name": name, "arguments": json.dumps(args)}


def answer(text="Terminé", phase="final_answer"):
    return {
        "type": "message",
        "role": "assistant",
        "phase": phase,
        "content": [{"type": "output_text", "text": text}],
    }


def payload(env, n=-1):
    return json.loads(env.requests[n].content)


def test_stream_and_edit(env):
    (env.root / "a.txt").write_bytes(b"hello\r\n")
    initial = [
        {"type": "reasoning", "encrypted_content": "opaque", "summary": []},
        answer("Je regarde", "commentary"),
        invoke("read_file", path="a.txt", start=1, count=10),
    ]
    env.replies.extend(
        [
            response(*initial),
            response(
                invoke(
                    "edit_file",
                    "two",
                    path="a.txt",
                    old_text="hello",
                    new_text="bonjour",
                    replace_all=False,
                )
            ),
            httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text='data: {"type":"response.output_text.delta","delta":"Ter"}\n\n'
                + "data: "
                + json.dumps({"type": "response.completed", "response": response(answer())})
                + "\n\n",
            ),
        ]
    )
    assert env.engine.start(env.s, "Traduis") == "Terminé"
    assert payload(env, 0)["store"] is False
    assert payload(env, 0)["input"][0]["role"] == "developer"
    assert payload(env, 1)["input"][:-1] == payload(env, 0)["input"] + initial
    assert payload(env, 2)["input"][-1]["call_id"] == "two"
    assert (env.root / "a.txt").read_bytes() == b"bonjour\r\n"
    assert env.s.usage["requests"] == 3
    assert ("delta", "Ter") in env.ui.events
    assert env.store.get(env.s.id).last == "Terminé"
    env.ws.apply(env.s.turns[-1]["changes"], reverse=True)
    assert (env.root / "a.txt").read_bytes() == b"hello\r\n"


def test_persistent_real_contract_and_resume(env):
    env.s.persistent = True
    env.s.effort = "max"
    env.replies.extend(
        [
            response(status="queued"),
            response(
                {"type": "reasoning_deadline", "reason": "activated", "deadline": "2030-01-03T00:00:00Z"},
                {"type": "clock_call", "call_id": "clock1"},
                {"type": "clock_call_output", "call_id": "clock1", "output": "2027"},
                invoke("write_file", path="new.txt", content="ok"),
            ),
            response(answer(), rid="resp_B"),
        ]
    )
    assert not env.engine.start(env.s, "Crée le fichier", detach=True)
    saved = env.store.get(env.s.id)
    assert saved.pending["rid"] == "resp_A"
    assert env.engine.run(saved) == "Terminé"
    for idx in (0, 2):
        data = payload(env, idx)
        assert data["reasoning"] == {"experimental": {"persistent": {"deadline": "24h"}}}
        assert data["background"] and data["store"]
        assert {"type": "clock"} in data["tools"]
        assert not {"truncation", "conversation", "stream"} & data.keys()
    assert env.requests[1].url.path == "/v1/responses/resp_A"
    assert payload(env)["previous_response_id"] == "resp_A"
    assert len(payload(env)["input"]) == 1
    assert payload(env)["input"][0]["call_id"] == "one"
    assert env.ws.read("new.txt") == "ok"
    assert not saved.pending


def test_double_tool_call_is_not_replayed(env):
    call = invoke("write_file", path="new.py", content="Bonjour")
    env.replies.extend([response(call, call), response(answer())])
    env.engine.start(env.s, "Écris")
    assert len(env.s.turns[-1]["changes"]) == 1
    assert len(payload(env)["input"]) == len(payload(env, 0)["input"]) + 4


def test_read_only_enforced_even_for_bad_server(env):
    from asclii.tools import Toolbox

    box = Toolbox(env.ws, env.ui, env.store.config, env.jobs, {}, "read")
    engine = Engine(env.store, env.client, env.ui, box, env.ext)
    env.replies.extend(
        [response(invoke("write_file", path="shouldnt_exist", content="x")), response(answer())]
    )
    engine.start(env.s, "Analyse")
    assert not (env.root / "shouldnt_exist").exists()
    assert "non autorisé" in payload(env)["input"][-1]["output"]


def test_error_and_retry(env):
    env.replies.extend(
        [httpx.Response(401, json={"error": {"message": env.client.key}}), response(answer())]
    )
    with pytest.raises(APIError) as err:
        env.engine.start(env.s, "bonjour")
    assert env.client.key not in str(err.value)
    assert not env.s.pending
    assert env.engine.start(env.s, "bonjour") == "Terminé"


def test_crash_reconciles_file(env, monkeypatch):
    original = env.ws.apply

    def crash(changes):
        original(changes)
        raise KeyboardInterrupt

    monkeypatch.setattr(env.ws, "apply", crash)
    env.replies.extend([response(invoke("write_file", path="new.py", content="OK")), response(answer())])
    with pytest.raises(Problem, match="suspendu"):
        env.engine.start(env.s, "Fais-le")
    s = env.store.get(env.s.id)
    assert s.pending["intent"]["path"] == "new.py"
    assert env.engine.run(s) == "Terminé"
    assert len(s.turns[0]["changes"]) == 1
    assert "reprise" in payload(env)["input"][-1]["output"]


def test_persistent_replay_after_expired_reference(env):
    env.s.persistent = True
    items = [
        {"type": "reasoning_deadline", "reason": "activated", "deadline": "2030-01-03T00:00:00Z"},
        {"type": "reasoning", "encrypted_content": "opaque", "summary": []},
        answer("Je vérifie", "commentary"),
        invoke("write_file", path="une-fois.md", content="fait"),
    ]
    env.replies.extend(
        [
            response(*items),
            httpx.Response(400, json={"error": {"code": "previous_response_not_found"}}),
            response(answer("Terminée"), rid="resp_C"),
        ]
    )
    assert env.engine.start(env.s, "Écris une seule fois.") == "Terminée"
    assert payload(env, 1)["previous_response_id"] == "resp_A"
    assert "previous_response_id" not in payload(env, 2)
    assert payload(env, 2)["input"][:-1] == payload(env, 0)["input"] + items
    assert payload(env, 2)["input"][-1] == payload(env, 1)["input"][-1]
    assert payload(env, 0)["include"] == ["reasoning.encrypted_content"]
    assert len(env.s.turns[-1]["changes"]) == 1
    assert env.s.usage["requests"] == 2
