import json

import httpx
import pytest

from asclii.common import ASTRA, Problem
from asclii.models import ENDPOINTS, MODELS, SNAPSHOTS, catalog, efforts, model_info, normalize
from asclii.provider import APIError, response_body, stream_events


def body(model=ASTRA, **options):
    return response_body(
        model=model,
        instructions="test",
        items=[{"role": "user", "content": "salut"}],
        tools=[],
        options=options,
    )


@pytest.mark.parametrize("name", ["astra", "GPT 6.3 Astra", "gpt-6.3-astra", "openai/gpt-6.3-astra", "6.3"])
def test_alias(name):
    assert normalize(name) == ASTRA


def test_model_hints_preserve_ids():
    assert len(MODELS) >= 100
    for name in [*MODELS, *SNAPSHOTS]:
        assert model_info(name)["api"] in ENDPOINTS
        assert normalize(name) == name
    assert normalize("ft:gpt-4.1:Acme:slim:aBc123") == "ft:gpt-4.1:Acme:slim:aBc123"
    assert model_info("gpt-image-1")["api"] == "image_generation"
    assert model_info("gpt-3.5-turbo-instruct")["api"] == "completions"
    assert model_info("ft:gpt-4.1-mini-2025-04-14:org:label:key")["tools"]


def test_fixed_reasoning_and_persistent():
    assert "reasoning" not in body()
    assert body(effort="max")["reasoning"] == {"effort": "max"}
    assert body(fast=True)["service_tier"] == "fast"
    assert "stream" not in body("gpt-5.5-pro")
    assert body("gpt-5.6-sol", effort="max")["reasoning"]["effort"] == "max"
    assert "none" not in efforts("gpt-5.3-codex")
    assert body(persistent=True, effort="max", thinking=True)["reasoning"] == {
        "experimental": {"persistent": {"deadline": "24h"}},
        "summary": "auto",
    }
    with pytest.raises(Problem):
        body("gpt-6.2-astra", persistent=True)
    with pytest.raises(Problem):
        body(effort="none")
    with pytest.raises(Problem):
        body(effort="infinite")


def test_catalog_pagination_and_private_cache(env):
    assert not env.requests
    env.replies.extend(
        [
            {
                "data": [{"id": "ft:gpt-test:Acme:x:AA"}, {"id": "new-model"}],
                "has_more": True,
                "last_id": "new-model",
            },
            {"data": [{"id": "voice-future"}, {"id": "new-model"}]},
        ]
    )
    ids, source = catalog(env.client, env.home)
    assert ids == ["ft:gpt-test:Acme:x:AA", "new-model", "voice-future"]
    assert str(env.requests[-1].url) == "https://api.openai.com/v1/models?after=new-model"
    assert env.requests[0].headers["authorization"] == "Bearer " + env.client.key
    assert all(env.client.key not in str(p) for p in (env.home / "models").glob("*"))
    assert catalog(env.client, env.home, refresh=False)[0] == ids
    env.client.project = "proj_other"
    env.replies.append({"data": [{"id": "project-specific"}]})
    assert catalog(env.client, env.home, refresh=False)[0] == ["project-specific"]
    assert env.requests[-1].headers["OpenAI-Project"] == "proj_other"
    env.replies.append(httpx.Response(503))
    assert "cache" in catalog(env.client, env.home)[1]


def test_offline_reference(env):
    env.client.key = ""
    ids, src = catalog(env.client, env.home)
    assert ASTRA in ids and "Référence" in src and not env.requests


def test_unauthorized_not_hidden_by_cache(env):
    env.replies.extend([{"data": [{"id": ASTRA}]}, httpx.Response(401), httpx.Response(503)])
    assert catalog(env.client, env.home)[0] == [ASTRA]
    with pytest.raises(APIError):
        catalog(env.client, env.home)
    with pytest.raises(APIError):
        catalog(env.client, env.home, verify=True)


@pytest.mark.parametrize("code", [400, 401, 403, 404, 429, 500, 502, 503])
def test_errors_never_leak_key_or_resubmit(env, code):
    env.replies.append(
        httpx.Response(code, json={"error": {"code": "sample", "message": "Bad " + env.client.key}})
    )
    with pytest.raises(APIError) as err:
        env.client.response(body(), lambda s: None)
    assert str(code) in str(err.value)
    assert env.client.key not in str(err.value)
    assert len(env.requests) == 1


def test_reject_redirect(env):
    env.replies.append(httpx.Response(302, headers={"Location": "https://example.org/"}))
    with pytest.raises(APIError):
        env.client.models()
    assert len(env.requests) == 1
    with pytest.raises(Problem):
        env.client.request("GET", "//example.org/")
    with pytest.raises(Problem):
        env.client.retrieve("../secrets")


def test_partial_stream(env):
    env.replies.append(
        httpx.Response(
            200,
            headers={"Content-type": "text/event-stream"},
            text=': saved\n\ndata: {"type":"response.output_text.delta","delta":"incomplet"}\n\n',
        )
    )
    parts = []
    with pytest.raises(APIError, match="Flux interrompu"):
        env.client.response(body(), parts.append)
    assert parts == ["incomplet"]


def test_sse_multiline():
    assert list(
        stream_events(["event: message", 'data: {"key":', 'data: "ok"}', "", "data: [DONE]", ""])
    ) == [{"key": "ok"}]


def test_poll_reconnect_and_cancel(env, monkeypatch):
    monkeypatch.setattr("asclii.provider.time.sleep", lambda delay: None)
    env.replies.extend(
        [
            httpx.Response(502),
            {"status": "queued"},
            {"status": "in_progress"},
            {"status": "completed"},
            {"status": "cancelled"},
        ]
    )
    events = []
    assert env.client.poll("resp_001", events.append)["status"] == "completed"
    assert len(events) == 3 and events[0] == "Reconnexion 1"
    assert env.client.cancel("resp_001")["status"] == "cancelled"
    assert env.requests[-1].url.path == "/v1/responses/resp_001/cancel"


def test_legacy_chat_tool_cycle(env):
    (env.root / "notes.md").write_text("Bonjour", "utf-8")
    env.s.model = "gpt-audio-1.5"
    env.replies.extend(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_x",
                                    "type": "function",
                                    "function": {
                                        "name": "read_file",
                                        "arguments": json.dumps(
                                            {"path": "notes.md", "start": 1, "count": 20}
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
            {
                "choices": [{"message": {"role": "assistant", "content": "Bonjour"}}],
                "usage": {"prompt_tokens": 15, "completion_tokens": 9},
            },
        ]
    )
    assert env.engine.start(env.s, "Lis les notes.") == "Bonjour"
    assert all(r.url.path == "/v1/chat/completions" for r in env.requests)
    followup = json.loads(env.requests[1].content)
    assert followup["messages"][-1]["role"] == "tool" and "Bonjour" in followup["messages"][-1]["content"]
    assert env.s.usage["input"] == 15


def test_deadline_failure(env):
    env.s.persistent = True
    env.replies.append(
        {
            "status": "incomplete",
            "output": [],
            "incomplete_details": {"reason": "reasoning_deadline_exceeded"},
        }
    )
    with pytest.raises(Problem, match="Délai Persistent expiré"):
        env.engine.start(env.s, "Test")
    assert not env.s.pending


def test_failed_json_response_preserves_usage_and_ends_turn(env):
    env.replies.append(
        {
            "status": "failed",
            "error": {"code": "server_error", "message": "Calcul interrompu"},
            "usage": {"input_tokens": 23, "output_tokens": 7},
        }
    )
    with pytest.raises(APIError, match="Calcul interrompu"):
        env.engine.start(env.s, "Test")
    saved = env.store.get(env.s.id)
    assert not saved.pending and len(env.requests) == 1
    assert saved.usage["requests"] == 1 and saved.usage_by_key[env.client.usage_id]["input"] == 23


@pytest.mark.parametrize(
    ("mime", "data"),
    [
        ("application/json", "[]"),
        ("text/event-stream", "data: null\n\n"),
        ("text/event-stream", 'data: {"type":"response.completed"}\n\n'),
        ("text/event-stream", 'data: {"type":"response.completed","response":null}\n\n'),
    ],
)
def test_invalid_stream_never_confirms_or_replays(env, mime, data):
    env.replies.append(httpx.Response(200, headers={"content-type": mime}, text=data))
    with pytest.raises(APIError):
        env.engine.start(env.s, "Test")
    assert len(env.requests) == 1 and env.s.pending["stage"] == "submitting"


def test_repeating_catalog_page_cycle_stops(env):
    env.replies.extend({"data": [{"id": name}], "has_more": True} for name in ("a", "b", "a"))
    with pytest.raises(APIError, match="Pagination"):
        env.client.models()
    assert len(env.requests) == 3
