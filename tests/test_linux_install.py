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
    def apply(root, number, *, cancelled):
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
