import sys
from types import SimpleNamespace

import httpx
import pytest

from asclii.engine import Engine
from asclii.extensions import Extensions
from asclii.processes import Jobs
from asclii.provider import OpenAI
from asclii.state import Session, Store
from asclii.tools import Toolbox
from asclii.workspace import Workspace


class Display:
    def __init__(self):
        self.events = []
        self.accept = True

    def __getattr__(self, key):
        def event(*args, **kwargs):
            self.events.append((key, *args))
            if key == "confirm":
                return self.accept

        return event


@pytest.fixture
def env(tmp_path, monkeypatch):
    # Aucun dialogue avec le vrai trousseau du bureau lors des tests.
    if sys.platform == "linux":
        from asclii.state import Vault

        monkeypatch.setattr(Vault, "can_save", False)
    home = tmp_path / "local"
    monkeypatch.setenv("ASCLII_HOME", str(home))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("AI_GATEWAY_API_KEY", raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    root = tmp_path / "démo avec espaces"
    root.mkdir()
    store = Store(home)
    ws = Workspace(root, home)
    ui = Display()
    jobs = Jobs()
    ext = Extensions(home, root, store.config)
    box = Toolbox(ws, ui, store.config, jobs, {}, "auto")
    requests = []
    replies = []

    def mock(req):
        requests.append(req)
        if not replies:
            raise AssertionError(f"Appel imprévu {req.url}")
        reply = replies.pop(0)
        if callable(reply):
            return reply(req)
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(200, json=reply)

    client = OpenAI("local-test-key-123456", transport=httpx.MockTransport(mock))
    engine = Engine(store, client, ui, box, ext)
    s = Session(str(root))
    yield SimpleNamespace(**locals())
    client.close()
    jobs.stop()
