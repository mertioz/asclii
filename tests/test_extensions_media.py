from __future__ import annotations

import base64
import io
import json
import sys

import httpx
import pytest
from rich.console import Console

from asclii import media
from asclii.application import App
from asclii.common import Problem
from asclii.extensions import parse_mcp
from asclii.ui import UI


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), color_system=None))
    a = App(env.store, ui, env.s, client=env.client)
    yield a
    a.close()


def test_stdio_mcp_lifecycle(app, env, monkeypatch):
    file = env.root / "serveur démo.py"
    file.write_text(
        """
import json,sys,os
for line in sys.stdin:
    obj=json.loads(line)
    if "id" not in obj:continue
    result={}
    if obj["method"]=="initialize":result={"protocolVersion":"2025-11-25","capabilities":{"tools":{}}}
    if obj["method"]=="tools/list":result={"tools":[{"name":"echo","inputSchema":{"type":"object"}}]}
    if obj["method"]=="tools/call":
        args=obj["params"]["arguments"]
        result={"content":[{"type":"text","text":args["value"]+"="+str("OPENAI_API_KEY" in os.environ)}]}
    print(json.dumps({"jsonrpc":"2.0","id":obj["id"],"result":result}),flush=True)
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(app.ui, "confirm", lambda *args: True)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-123")
    app.execute("/mcp add test " + json.dumps([sys.executable, str(file)]))
    assert not app.servers
    app.execute("/mcp connect test")
    server = app.servers["test"]
    assert server.tools["echo"]["name"] == "echo"
    assert server.call("echo", {"value": "OK"}) == "OK=False"
    app.execute("/mcp tools")
    app.execute('/mcp call test echo {"value":"salut"}')
    assert "salut=False" in app.ui.console.file.getvalue()
    app.execute("/mcp disconnect test")
    assert server.proc.poll() is not None
    app.execute("/mcp remove test")
    assert not app.cfg.mcp and not app.servers


def test_mcp_reject_unsafe_urls():
    for url in [
        "http://example.org",
        "https://user:pass@example.org",
        "https://example.org?token=redacted",
    ]:
        with pytest.raises(Problem):
            parse_mcp(url)
    assert parse_mcp("http://127.0.0.1:8000/mcp")["url"]
    assert parse_mcp('"C:\\a b\\server.exe" --work test')["argv"] == [
        r"C:\a b\server.exe",
        "--work",
        "test",
    ]


def test_image_audio_and_others(app, env):
    png = b"\x89PNG\r\n\x1a\nmock"
    pcm = bytes(24000)
    wav = media.make_wav(pcm)
    assert media.read_pcm(wav) == pcm
    (env.root / "audio.wav").write_bytes(wav)
    env.replies.extend(
        [
            {"data": [{"b64_json": base64.b64encode(png).decode()}]},
            httpx.Response(200, content=wav),
            {"text": "Bonjour depuis le fichier."},
            {"data": [{"embedding": [1, 2, 3]}]},
            {"results": [{"flagged": False}]},
            {"choices": [{"text": "ok"}]},
        ]
    )
    app.execute("/image Un carré orange")
    assert next(env.root.glob("*.png")).read_bytes() == png
    app.execute("/speak bonjour")
    assert next(env.root.glob("asclii-*.wav")).read_bytes() == wav
    assert "Bonjour" in app.execute("/transcribe audio.wav")
    assert "3 dimensions" in app.execute("/embed Salut")
    assert "flagged" in app.execute("/moderate Salut")
    app.change_model("davinci-002")
    assert app.execute("test") == "ok"
    assert [r.url.path for r in env.requests] == [
        "/v1/images/generations",
        "/v1/audio/speech",
        "/v1/audio/transcriptions",
        "/v1/embeddings",
        "/v1/moderations",
        "/v1/completions",
    ]
    assert b"gpt-transcribe" in env.requests[2].content and b"RIFF" in env.requests[2].content
    assert app.s.usage["requests"] == 6


def test_media_attachments(app, env):
    (env.root / "picture.png").write_bytes(b"png")
    (env.root / "sound.wav").write_bytes(b"wav")
    (env.root / "document.pdf").write_bytes(b"%pdf-1.6")
    env.replies.append(
        {
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "ok"}]}],
        }
    )
    app.execute("Analyse @picture.png @sound.wav @document.pdf")
    content = json.loads(env.requests[0].content)["input"][-1]["content"]
    assert [block["type"] for block in content] == [
        "input_text",
        "input_image",
        "input_audio",
        "input_file",
    ]
    assert content[1]["image_url"] == "data:image/png;base64,cG5n"
    assert content[2]["audio_url"].startswith("data:audio/wav;base64,")
    assert content[3]["filename"] == "document.pdf"
    assert "base64" not in str(app.s.turns)


@pytest.mark.parametrize(
    "model,reply,done",
    [
        ("gpt-realtime-2.1-mini", "response.output_text.delta", "response.done"),
        ("gpt-live-transcribe", "conversation.item.input_audio_transcription.completed", ""),
        ("gpt-realtime-translate", "session.output_transcript.delta", "session.closed"),
        ("gpt-live-1.1", "session.output_transcript.delta", "session.closed"),
    ],
)
def test_websocket_contract(env, monkeypatch, model, reply, done):
    class Socket:
        def __init__(self):
            self.sent = []
            self.events = (
                [{"type": "session.started"}]
                if model == "gpt-live-1.1"
                else [{"type": "session.created"}, {"type": "session.updated"}]
            )
            self.events.append({"type": reply, "delta": "bonjour", "transcript": "bonjour"})
            if done:
                self.events.append({"type": done, "response": {"status": "completed"}})

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def recv(self, timeout):
            return json.dumps(self.events.pop(0))

        def send(self, value):
            self.sent.append(json.loads(value))

    sock = Socket()
    urls = []

    def mock(url, **kwargs):
        urls.append(url)
        assert kwargs["additional_headers"]["Authorization"] == "Bearer " + env.client.key
        return sock

    monkeypatch.setattr(media, "connect", mock)
    result = media.exchange(
        env.client, model, text="salut", pcm=b"\0" * 24000 if done != "response.done" else b""
    )
    assert result[0] == "bonjour"
    assert urls[0].startswith("wss://api.openai.com/v1/")
    if model == "gpt-live-transcribe":
        assert sock.sent[-1]["type"] == "input_audio_buffer.commit"
    if model == "gpt-realtime-translate":
        assert sock.sent[-1]["type"] == "session.close"
    if model == "gpt-live-1.1":
        assert sock.sent[0]["type"] == "session.start"
    if model == "gpt-realtime-2.1-mini":
        assert sock.sent[-1]["type"] == "response.create"
