from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from asclii import __version__, updates
from asclii.application import App
from asclii.common import Problem
from asclii.state import Settings
from asclii.ui import UI

DATA = b"Fichier de test inerte"
VERSION = "9.15.10"


def release(number=VERSION):
    return {
        "draft": False,
        "prerelease": False,
        "tag_name": "v" + number,
        "assets": [
            {
                "name": updates.ASSET,
                "state": "uploaded",
                "size": len(DATA),
                "digest": "sha256:" + hashlib.sha256(DATA).hexdigest(),
                "browser_download_url": f"{updates.DOWNLOAD}/download/v{number}/{updates.ASSET}",
            }
        ],
    }


@pytest.fixture
def updater(env, monkeypatch):
    monkeypatch.delenv("ASCLII_NO_UPDATE", raising=False)
    root = env.root
    (root / "current.txt").write_text(__version__, "ascii")
    service = updates.Updates(env.home, env.store.config, transport=env.client.transport)
    service.root = root
    yield service
    service.close()


@pytest.mark.parametrize(
    "tag", ["1.2", "v1.2.3", "1.2.3-dev", "2.1.1/../path", None, 123, "09.3.0", "1.0.0\n"]
)
def test_stable_versions_only(tag):
    with pytest.raises(Problem):
        updates.version(tag)
    assert updates.version("1.11.0") > updates.version("1.2.18")


@pytest.mark.parametrize(
    "change",
    [
        {"size": 0},
        {"size": updates.MAX_SIZE + 1},
        {"digest": "sha256:abc"},
        {"digest": None},
        {"name": "other.exe"},
        {"state": "pending"},
        {"browser_download_url": "https://example.org/fake.exe"},
    ],
)
def test_bad_manifest_never_downloaded(env, updater, change):
    data = release()
    data["assets"][0].update(change)
    env.replies.append(data)
    with pytest.raises(Problem):
        updater.check(install=True)
    assert len(env.requests) == 1


@pytest.mark.parametrize(
    "change", [{"draft": True}, {"prerelease": True}, {"tag_name": "v1.4.0-rc1"}, {"assets": []}]
)
def test_no_previews(change):
    with pytest.raises(Problem):
        updates.Release.parse({**release(), **change})


def test_background_download_and_verified_activation(env, updater, monkeypatch):
    env.replies.extend(
        [
            release(),
            httpx.Response(
                302,
                headers={
                    "Location": "https://release-assets.githubusercontent.com/asset?signature=temporary"
                },
            ),
            httpx.Response(200, content=DATA),
        ]
    )
    calls = []

    def activate(installer, base, number):
        calls.append((installer.read_bytes(), base, number))
        (base / "current.txt").write_text(number, "ascii")

    monkeypatch.setattr(updates, "activate", activate)
    signal = threading.Event()
    updater.start(lambda msg: signal.set())
    assert signal.wait(6)
    assert calls == [(DATA, env.root, VERSION)]
    assert not updater.due()
    assert updates.active_number(env.root) == VERSION
    assert updater.check(install=True, automatic=True) == ""
    assert len(env.requests) == 3 and str(env.requests[0].url) == updates.LATEST
    assert all(r.method == "GET" and "authorization" not in r.headers for r in env.requests)
    assert "signature" not in updater.state.read_text("utf-8")
    assert "prêt" in updater.read_state()["message"]


def test_untrusted_or_truncated_download_keeps_current(env, updater, monkeypatch):
    monkeypatch.setattr(updates, "activate", lambda *a: pytest.fail("Activation imprévue"))
    for response in (
        httpx.Response(200, content=DATA + b"x"),
        httpx.Response(200, content=DATA[1:]),
        httpx.Response(200, content=DATA[::-1]),
        httpx.Response(302, headers={"Location": "https://github.com.evil.example/a"}),
        httpx.Response(302, headers={"Location": "http://github.com/a"}),
        httpx.Response(302, headers={"Location": "https://user@github.com/a"}),
    ):
        env.replies.extend([release(), response])
        with pytest.raises(Problem):
            updater.check(install=True)
        assert updates.active_number(env.root) == __version__ and not env.replies


def test_current_and_older_releases_do_not_launch(env, updater):
    for number in (__version__, "1.0.0"):
        env.replies.append(release(number))
        assert "à jour" in updater.check(install=True)
    assert len(env.requests) == 2


def test_check_only_and_automatic_opt_out(env, updater, monkeypatch):
    env.replies.append(release())
    assert "disponible" in updater.check(install=False)
    assert len(env.requests) == 1
    monkeypatch.setenv("ASCLII_NO_UPDATE", "1")
    assert not updater.automatic
    updater.start(lambda msg: pytest.fail(msg))
    assert updater.thread is None
    monkeypatch.delenv("ASCLII_NO_UPDATE")
    updater.cfg.auto_update = False
    assert updater.check(install=True, automatic=True) == ""
    assert len(env.requests) == 1
    updater.root = None
    updater.cfg.auto_update = True
    assert not updater.automatic
    env.replies.append(release())
    assert "installe" in updater.check(install=True) and len(env.requests) == 2


def test_network_failure_backoff_and_parallel_lock(env, updater):
    env.replies.append(httpx.Response(503))
    with pytest.raises(Problem, match="503"):
        updater.check(install=True, automatic=True)
    assert not updater.due()
    assert updater.check(install=True, automatic=True) == ""
    with updates._lock(env.home / "update.lock"), pytest.raises(Problem, match="autre terminal"):
        updater.check(install=True)
    assert len(env.requests) == 1


def test_deactivation_while_fetching(env, updater, monkeypatch):
    def disable(req):
        Settings(auto_update=False).save(env.home)
        return httpx.Response(200, content=DATA)

    env.replies.extend([release(), disable])
    monkeypatch.setattr(updates, "activate", lambda *a: pytest.fail("Activation imprévue"))
    with pytest.raises(Problem, match="interrompue"):
        updater.check(install=True, automatic=True)


def test_installer_isolated_env_and_result(env, updater, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-deepseek")
    monkeypatch.setenv("GITHUB_TOKEN", "fake-github")
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "old")

    def run(argv, **kwargs):
        assert not any(
            name in kwargs["env"]
            for name in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GITHUB_TOKEN", "_PYI_APPLICATION_HOME_DIR")
        )
        assert "/NORESTART" in argv and "/NOCLOSEAPPLICATIONS" in argv
        assert Path(argv[0]).name == updates.ASSET
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(updates.subprocess, "run", run)
    with pytest.raises(Problem, match="non confirmée"):
        updates.activate(env.root / updates.ASSET, env.root, VERSION)


def test_update_preferences_are_local(env):
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    try:
        app.execute("/update off")
        assert not Settings.load(env.home).auto_update
        app.execute("/update status")
        app.execute("/update on")
        assert Settings.load(env.home).auto_update
        assert not env.requests
    finally:
        app.close()
