"""Parcours sur navigateur installé, profil temporaire et site de test en boucle locale."""

import io
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from rich.console import Console

from asclii.application import App
from asclii.browser import Browser, installed, url
from asclii.common import Problem
from asclii.ui import UI

HTML = """<!doctype html><meta charset=utf-8><title>Essai</title>
<input type=password value=mot-cache><input aria-label="Nom" id="nom">
<select id=lang><option value=en>English</option><option value=fr>Français</option></select>
<input type=checkbox id=check><input type=file id=file>
<button onclick="document.querySelector('output').textContent='Bonjour '+document.getElementById('nom').value">Envoyer</button>
<output></output><a target="_blank" href="/suite">Ouvrir</a>
<a download="fiche.txt" href="/file">Fichier</a>
<iframe srcdoc="<button>Interne</button>"></iframe>
"""


@pytest.fixture
def site():
    class Local(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain" if self.path == "/file" else "text/html")
            self.end_headers()
            self.wfile.write(b"document" if self.path == "/file" else HTML.encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Local) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join(3)


@pytest.fixture
def executable():
    choices = installed()
    if not choices:
        pytest.skip("Aucun navigateur Chromium installé")
    return next(iter(choices.values()))


def ref(snapshot, caption):
    return re.search(re.escape(caption) + r".*?\[ref=([^\]]+)\]", snapshot)[1]


def test_real_windows_tabs_actions(env, site, executable):
    browser = Browser()

    def go(action, target="", value="", tab=""):
        return browser.run(env.ws, action, tab=tab, target=target, value=value, headless=True)

    try:
        snap = go("open", site + "?private=confidentiel")
        assert "mot-cache" not in snap and "confidentiel" not in snap
        first = browser.current
        button = ref(snap, 'button "Envoyer"')
        go("fill", ref(snap, 'textbox "Nom"'), "Ana")
        go("click", button)
        assert "Vérifié" in go("expect", "css=output", "Bonjour Ana")
        assert "Bonjour Ana" in go("read")
        go("click", ref(snap, 'button "Interne"'))
        go("select", "css=#lang", "fr")
        go("check", "css=#check")
        assert "checked" in go("snapshot")
        go("uncheck", "css=#check")
        go("press", "css=#nom", "End")
        go("hover", button)
        go("wait", button)
        go("scroll", value="160")
        go("download", "text=Fichier", "fiche.txt")
        assert env.ws.read("fiche.txt") == "document"
        go("upload", "css=#file", "fiche.txt")
        go("screenshot", value="preuve.png")
        assert (env.root / "preuve.png").read_bytes().startswith(b"\x89PNG")
        with pytest.raises(Problem):
            go("screenshot", value="preuve.png")
        go("click", "text=Ouvrir")
        assert "/suite" in go("tabs")
        go("window", site)
        second = browser.current
        assert first != second and len(set(re.findall("fenêtre ([0-9]+)", go("tabs")))) == 2
        go("open", site)
        assert len(browser.tabs) == 4
        with pytest.raises(Problem, match="périmée"):
            go("click", button)
        go("use", tab=first)
        go("goto", site + "deux")
        with pytest.raises(Problem, match="périmée"):
            go("click", button)
        go("back")
        go("forward")
        go("reload")
        go("close", tab=second)
        assert len(browser.tabs) == 3 and second not in go("tabs")
        with pytest.raises(Problem, match="Onglet indisponible"):
            go("click", "text=Envoyer", tab=second)
    finally:
        browser.close()


def test_detach_keeps_external_browser_open(env, site, executable, tmp_path):
    from playwright.sync_api import sync_playwright

    profile = tmp_path / "profil"
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            profile,
            executable_path=executable,
            headless=True,
            chromium_sandbox=True,
            args=["--remote-debugging-port=0"],
        )
        try:
            page = ctx.pages[0]
            page.goto(site)
            port = (profile / "DevToolsActivePort").read_text().splitlines()[0]
            browser = Browser()
            try:
                assert site in browser.run(env.ws, "attach", target=port, manual=True)
                browser.run(env.ws, "fill", target="css=#nom", value="Bob")
                browser.run(env.ws, "click", target="text=Envoyer")
                browser.run(env.ws, "stop", manual=True)
                assert page.locator("output").inner_text() == "Bonjour Bob"
            finally:
                browser.close()
        finally:
            ctx.close()


def test_browser_tool_and_model_resume(env, site, executable, monkeypatch):
    cfg = env.store.config
    app = App(
        env.store,
        UI(cfg, interactive=False, console=Console(file=io.StringIO())),
        env.s,
        permission="full",
        client=env.client,
    )
    run = app.browser.run
    monkeypatch.setattr(app.browser, "run", lambda *a, **kw: run(*a, **kw, headless=True))

    def call(cid, action, target="", value=""):
        args = {"action": action, "tab": "", "target": target, "value": value}
        return {"type": "function_call", "call_id": cid, "name": "browser", "arguments": json.dumps(args)}

    def result(*calls):
        return {"status": "completed", "output": list(calls), "output_text": "" if calls else "Fini"}

    def fill(req):
        snapshot = json.loads(req.content)["input"][-1]["output"]
        return httpx.Response(
            200,
            json=result(
                call("b", "fill", ref(snapshot, 'textbox "Nom"'), "Lou"),
                call("c", "click", ref(snapshot, 'button "Envoyer"')),
            ),
        )

    env.replies.extend(
        [
            result(call("a", "open", site)),
            fill,
            result(
                call("d", "expect", "css=output", "Bonjour Lou"), call("e", "screenshot", "", "test.png")
            ),
            result(),
        ]
    )
    try:
        assert app.execute("/browser task Saisis Lou puis vérifie") == "Fini"
        payload = json.loads(env.requests[-1].content)
        assert "Vérifié" in str(payload["input"][-3]) and "input_image" in str(payload["input"][-1])
        assert "Bonjour Lou" in app.execute("/browser read")
        trace = app.s.turns[-1]["trace"]
        assert trace[-2]["status"] == "vérifié" and len(trace) == 5
        assert "Lou" not in str(trace)
    finally:
        app.close()


def test_invalid_browser_operation(env):
    browser = Browser()
    try:
        with pytest.raises(Problem):
            browser.run(env.ws, "attach", target="9222")
        with pytest.raises(Problem):
            browser.run(env.ws, "attach", target="99999", manual=True)
        for t in ("javascript:1", "file:///etc/hosts", "https://user:test@example.org"):
            with pytest.raises(Problem):
                url(t)
        assert browser.driver is None
    finally:
        browser.close()


def test_scenario_multiple_windows_no_model(env, site, executable, monkeypatch):
    monkeypatch.setenv("ASCLII_BROWSER_HEADLESS", "1")
    app = App(
        env.store, UI(env.store.config, interactive=False), env.s, permission="full", client=env.client
    )
    steps = [
        {"tool": "browser", "action": "open", "target": site, "as": "premier"},
        {"tool": "browser", "action": "window", "target": site, "as": "second"},
        {"tool": "browser", "action": "fill", "tab": "premier", "target": "css=#nom", "value": "Luc"},
        {"tool": "browser", "action": "click", "tab": "premier", "target": "text=Envoyer"},
        {"tool": "browser", "action": "expect", "tab": "premier", "value": "Bonjour Luc"},
        {"tool": "browser", "action": "screenshot", "tab": "second", "value": "preuve.png"},
    ]
    try:
        (env.root / "actions.json").write_text(json.dumps(steps))
        app.execute("/harness run actions.json")
        assert app.last_run["trace"][-2]["status"] == "vérifié"
        assert (env.root / "preuve.png").exists() and len(app.browser.tabs) == 2
        assert not env.requests
    finally:
        app.close()
