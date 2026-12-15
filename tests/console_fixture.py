"""Fournisseur déterministe réservé aux essais ConPTY. Ce module n'est pas livré dans l'exécutable."""

from __future__ import annotations

import json
import time

import httpx

from asclii.main import main
from asclii.provider import ResponsesClient


class TokenStream(httpx.SyncByteStream):
    """Le texte s'interrompt au milieu pour vérifier que l'onde continue."""

    def __iter__(self):
        time.sleep(2.2)
        words = [
            "Je",
            "commence",
            "par",
            "reproduire",
            "le",
            "problème,",
            "puis",
            "je",
            "vérifie",
            "le",
            "correctif",
            "avec",
            "un",
            "test",
            "ciblé.",
            "Je",
            "termine",
            "en",
            "relisant",
            "les",
            "fichiers",
            "modifiés.",
        ]
        result = ""
        for index, word in enumerate(words):
            piece = (" " if index else "") + word
            result += piece
            yield (
                "data: " + json.dumps({"type": "response.output_text.delta", "delta": piece}) + "\n\n"
            ).encode()
            time.sleep(1.45 if index == 8 else 0.095)
        final = {
            "id": "resp_demo",
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": result}],
                }
            ],
            "usage": {"input_tokens": 18, "output_tokens": 30},
        }
        yield ("data: " + json.dumps({"type": "response.completed", "response": final}) + "\n\n").encode()


def fake(req):
    if req.url.host == "api.deepseek.com":
        assert req.headers["authorization"] == "Bearer test-deepseek-key-0123456789"
        assert "OpenAI-Organization" not in req.headers
        if req.url.path == "/models":
            return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]})
        assert req.url.path == "/responses" and json.loads(req.content)["model"] == "deepseek-v4-pro"
        return httpx.Response(
            200,
            json={
                "id": "014afc0c-52bc-4d38-bc66-1fe12235cfe1",
                "status": "completed",
                "usage": {"input_tokens": 10, "output_tokens": 5},
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "Réponse simulée avec Pro"}],
                    }
                ],
            },
        )
    assert req.url.host == "api.openai.com"
    assert req.headers["authorization"] == "Bearer test-asclii-key-0123456789"
    if req.url.path == "/v1/models":
        return httpx.Response(200, json={"data": [{"id": "gpt-6.3-astra"}, {"id": "gpt-6.2-sol"}]})
    assert req.url.path == "/v1/responses"
    body = json.loads(req.content)
    last = body["input"][-1]
    if last.get("content") == "Comment vas-tu vérifier le correctif ?":
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=TokenStream())
    if last.get("type") == "function_call_output":
        answer = "Modification vérifiée" if "criture" in last["output"] else "Action refusée"
        event = {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": answer}],
        }
    else:
        event = {
            "type": "function_call",
            "name": "write_file",
            "call_id": "call_local",
            "arguments": json.dumps({"path": "bonjour.txt", "content": "Bonjour depuis le terminal."}),
        }
    result = {
        "id": "resp_first",
        "status": "completed",
        "output": [event],
        "usage": {"input_tokens": 42, "output_tokens": 16},
    }
    events = [
        {"type": "response.output_text.delta", "delta": "Travail local"},
        {"type": "response.completed", "response": result},
    ]
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text="".join("data: " + json.dumps(e) + "\n\n" for e in events),
    )


original = ResponsesClient.__init__


def mocked(self, key="", organization="", project="", **kwargs):
    original(self, key, organization, project, transport=httpx.MockTransport(fake))


if __name__ == "__main__":
    ResponsesClient.__init__ = mocked
    raise SystemExit(main())
