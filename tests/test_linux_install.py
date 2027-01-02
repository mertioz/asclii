import errno
import os
from pathlib import Path

import pytest

from asclii import __version__, linux_install, updates
from asclii.common import Problem, atomic_write
from asclii.state import Settings

RELEASE = {"tag_name": "v9.8.7", "draft": False, "prerelease": False}


def test_exfat_exclusive_creation(tmp_path, monkeypatch):
    def unsupported(*args):
        raise OSError(errno.EPERM, "exFAT")

    monkeypatch.setattr(os, "link", unsupported)
    target = tmp_path / "rapport.txt"
    atomic_write(target, b"initial", exclusive=True)
    with pytest.raises(FileExistsError):
        atomic_write(target, b"nouveau", exclusive=True)
    assert target.read_bytes() == b"initial"


@pytest.fixture
def linux(env, monkeypatch):
    monkeypatch.delenv("ASCLII_NO_UPDATE", raising=False)
    monkeypatch.setattr(linux_install, "managed", lambda: True)
    monkeypatch.setattr(linux_install, "installation_root", lambda: env.root)
    (env.root / "current.txt").write_text(__version__)
    return updates.Updates(env.home, Settings(), transport=env.client.transport)


def test_linux_updates(env, linux, monkeypatch):
    def apply(root, number, *, revision=None, cancelled):
        assert revision is None
        assert not cancelled()
        assert root == env.root
        (root / "current.txt").write_text(number)

    monkeypatch.setattr(linux_install, "install_version", apply)
    linux.start(lambda _: pytest.fail())
    assert linux.thread is None
    assert "15 min" in str(linux.status())
    env.replies.extend([RELEASE, RELEASE, {**RELEASE, "tag_name": "v1.0.0"}])
    assert "disponible" in linux.check(install=False)
    assert updates.active_number(env.root) == __version__
    assert "prêt" in linux.check(install=True, automatic=True)
    assert "prêt" in linux.check(install=True)
    assert updates.active_number(env.root) == "9.8.7"
    assert all(str(r.url) == updates.LATEST for r in env.requests)
    linux.cfg.auto_update = False
    assert not linux.check(install=True, automatic=True)


@pytest.mark.parametrize("change", [{"prerelease": True}, {"draft": True}, {"tag_name": "v1.0.bad"}])
def test_linux_refuses_invalid_release(env, linux, change):
    env.replies.append({**RELEASE, **change})
    with pytest.raises(Problem):
        linux.check(install=True)
    assert updates.active_number(env.root) == __version__


def test_installation_verification_before_activation(env, monkeypatch):
    source = Path(__file__).parents[1]
    pointer = env.root / "current.txt"
    pointer.write_text("0.0.1")
    calls = []

    def fake_run(command, directory, **kwargs):
        calls.append(command)
        if "--verify-install" in command:
            return "asclii " + __version__
        if "models" in command:
            raise OSError("validation Vercel")

    monkeypatch.setattr(linux_install, "run", fake_run)
    with pytest.raises(OSError, match="Vercel"):
        linux_install.install_version(env.root, __version__, source=source)
    assert pointer.read_text() == "0.0.1"
    assert not (env.root / "versions" / __version__).exists()
    assert any("install" in c for c in calls)
    assert any("--verify-install" in c for c in calls)


def test_linux_update_tag_and_activation(env, linux, monkeypatch):
    pointer = env.root / "current.txt"
    calls = []

    def fake_run(command, directory, **kwargs):
        assert pointer.read_text() == __version__
        calls.append(command)
        if command[:2] == ["git", "clone"]:
            assert command[4:6] == ["v9.8.7", "https://github.com/mertioz/asclii.git"]
            project = Path(command[-1])
            project.mkdir()
            (project / "pyproject.toml").write_text('[project]\nname="asclii"\nversion="9.8.7"\n')
        if command[:2] == ["git", "rev-parse"]:
            return "a" * 40
        if "--verify-install" in command:
            return "asclii 9.8.7"

    monkeypatch.setattr(linux_install, "run", fake_run)
    env.replies.append(RELEASE)
    assert "9.8.7 prêt" in linux.check(install=True, automatic=True)
    assert pointer.read_text().strip() == "9.8.7"
    assert calls[-1][-3:] == ["-p", "vercel", "models"]


@pytest.mark.skipif(os.name == "nt", reason="Verrou Linux")
def test_newer_checkout_replaces_old_version_only(env, monkeypatch):
    # install-linux.sh charge le module du clone, même avec une autre version déjà installée.
    source = Path(__file__).parents[1] / "src/asclii/linux_install.py"
    monkeypatch.setattr(linux_install, "__file__", str(source))
    pointer = env.root / "current.txt"
    pointer.write_text("1.9.4")
    calls = []

    def install(root, number, *, source):
        assert (source / "src/asclii/cyber.py").is_file()
        calls.append(number)
        pointer.write_text(number)

    monkeypatch.setattr(linux_install, "install_version", install)
    for version in ("1.11.0", "1.11.0", "1.10.0"):
        linux_install.install_source(env.root, version)
    assert calls == ["1.11.0"]


def main_responses(number="9.8.7", revision="a" * 40):
    import httpx

    return [
        {"ref": "refs/heads/main", "object": {"type": "commit", "sha": revision}},
        httpx.Response(200, text=f'[project]\nname="asclii"\nversion="{number}"\n'),
    ]


def test_main_check_and_timer_use_same_pinned_revision(env, linux, monkeypatch):
    pointer = env.root / "current.txt"
    linux.set_channel("main")
    timer = updates.Updates(env.home, Settings(), transport=env.client.transport)
    assert timer.channel == "main" and "branche main" in str(timer.status())
    env.replies.extend(main_responses() + main_responses())
    calls = []

    def run(command, directory, **kw):
        assert pointer.read_text() == __version__
        calls.append(command)
        if command[:2] == ["git", "init"]:
            Path(command[-1]).mkdir()
        if command[:2] == ["git", "rev-parse"]:
            return "a" * 40
        if command[:2] == ["git", "checkout"]:
            (Path(directory) / "pyproject.toml").write_text('[project]\nname="asclii"\nversion="9.8.7"\n')
        if "--verify-install" in command:
            return "asclii 9.8.7"

    monkeypatch.setattr(linux_install, "run", run)
    assert "9.8.7 disponible" in linux.check(install=False)
    assert not calls and pointer.read_text() == __version__
    assert str(env.requests[0].url) == updates.MAIN_REF
    assert (
        str(env.requests[1].url)
        == f"https://raw.githubusercontent.com/{updates.REPO}/{'a' * 40}/pyproject.toml"
    )
    assert "9.8.7 prêt" in timer.check(install=True, automatic=True)
    assert [c[-1] for c in calls if c[:2] in (["git", "fetch"], ["git", "checkout"])] == ["a" * 40] * 2
    assert updates.active_number(env.root) == "9.8.7"
    assert linux_install.installed_revision(env.root, "9.8.7") == "a" * 40
    assert "aaaaaaaaaaaa" in str(linux.status())
    linux.set_channel("stable")
    assert timer.channel == "stable"
    env.replies.append(RELEASE)
    timer.check(install=True)
    assert str(env.requests[-1].url) == updates.LATEST


@pytest.mark.parametrize(
    "stage", ["ref", "type", "sha", "toml", "project", "version", "missing", "rate", "oversize"]
)
def test_bad_main_metadata_never_falls_back_to_up_to_date(env, linux, stage):
    import httpx

    linux.set_channel("main")
    ref, manifest = main_responses()
    if stage == "ref":
        ref["ref"] = "refs/tags/main"
    elif stage == "type":
        ref["object"]["type"] = "tree"
    elif stage == "sha":
        ref["object"]["sha"] = "../main"
    elif stage == "toml":
        manifest = httpx.Response(200, text="invalid")
    elif stage == "project":
        manifest = httpx.Response(200, text='[project]\nname="other"\nversion="9.9.9"')
    elif stage == "version":
        _, manifest = main_responses("9.8.7-rc1")
    elif stage == "missing":
        manifest = httpx.Response(404)
    elif stage == "rate":
        ref = httpx.Response(403)
    elif stage == "oversize":
        manifest = httpx.Response(200, content=b"X" * (1024 * 1024 + 1))
    env.replies.extend([ref, manifest])
    with pytest.raises(Problem):
        linux.check(install=True)
    assert "à jour" not in linux.read_state()["message"]
    assert updates.active_number(env.root) == __version__


@pytest.mark.parametrize("failure", ["fetch", "checkout", "version", "verify", "cancel"])
def test_main_failure_keeps_previous_installation(env, linux, monkeypatch, failure):
    linux.set_channel("main")
    env.replies.extend(main_responses())

    def fake_run(command, directory, **kw):
        if command[:2] == ["git", "init"]:
            Path(command[-1]).mkdir()
        if command[:2] == ["git", "rev-parse"]:
            mismatch = (failure == "fetch" and command[-1] == "FETCH_HEAD") or (
                failure == "checkout" and command[-1] == "HEAD"
            )
            return ("b" if mismatch else "a") * 40
        if command[:2] == ["git", "checkout"]:
            version = "9.8.6" if failure == "version" else "9.8.7"
            (Path(directory) / "pyproject.toml").write_text(
                f'[project]\nname="asclii"\nversion="{version}"'
            )
        if "--verify-install" in command:
            if failure == "cancel":
                Settings(auto_update=False).save(env.home)
            return "asclii 9.8.6" if failure == "verify" else "asclii 9.8.7"

    monkeypatch.setattr(linux_install, "run", fake_run)
    with pytest.raises(Problem):
        linux.check(install=True, automatic=True)
    assert updates.active_number(env.root) == __version__
    assert not (env.root / "versions/9.8.7").exists()


def test_main_equal_version_different_commit_or_older_no_install(env, linux, monkeypatch):
    linux.set_channel("main")
    path = env.root / "versions" / __version__ / "revision.txt"
    path.parent.mkdir(parents=True)
    path.write_text("b" * 40)
    monkeypatch.setattr(
        linux_install, "install_version", lambda *a, **kw: pytest.fail("installation injustifiée")
    )
    env.replies.extend(main_responses(__version__) + main_responses("0.0.1"))
    assert "sans hausse" in linux.check(install=True)
    assert "aucune rétrogradation" in linux.check(install=True)
    assert path.read_text() == "b" * 40


def test_update_channel_only_on_managed_linux(env):
    updater = updates.Updates(env.home, Settings(), transport=env.client.transport)
    updater.linux = False
    with pytest.raises(Problem):
        updater.set_channel("main")
    assert not env.requests


def test_channel_command_distinguishes_previous_check(env, linux):
    from asclii.application import App
    from asclii.ui import UI

    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    app.updates = linux
    try:
        env.replies.extend([RELEASE, *main_responses()])
        app.execute("/update check")
        assert "9.8.7 disponible" in str(linux.status())
        app.execute("/update main")
        assert "9.8.7 disponible" not in str(linux.status())
        app.execute("/update check")
        assert "9.8.7 disponible · main" in str(linux.status())
        assert len(env.requests) == 3 and updates.active_number(env.root) == __version__
        app.execute("/update stable")
        assert linux.channel == "stable"
    finally:
        app.close()
