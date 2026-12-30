import errno
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from asclii import processes
from asclii.common import Problem, redact
from asclii.workspace import Workspace


@pytest.mark.parametrize(
    "name",
    [
        "..",
        "../outside",
        "src/../../hidden",
        ".git/config",
        ".env",
        ".env.production",
        ".ssh/id_ed25519",
        "nested/creds.pem",
        "NUL",
        "con.txt",
        "src/secret:stream",
        "../secrets",
        r"\\server\share\file",
        r"\\?\C:\not-local",
        "x /bad",
        "foo/./../biz",
        "file\x1bname",
    ],
)
def test_boundary(env, name):
    with pytest.raises(Problem):
        env.ws.path(name)


def test_secrets_and_ignored_folders(env):
    for name in (
        ".gitignore",
        ".env",
        ".env.example",
        "client.key",
        "notes.txt",
        "build/out",
        "test/private.js",
        "test/a.py",
        ".git/config",
        "__pycache__/x.pyc",
    ):
        path = env.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test/*.js\n", "utf-8")
    assert set(env.ws.files()) == {".gitignore", ".env.example", "notes.txt", "test/a.py"}
    assert "private.js" not in env.ws.search("test")
    assert env.ws.read(".env.example").strip() == "test/*.js"
    assert list(env.ws.files(pattern="**/*.py")) == ["test/a.py"]
    assert "sk-proj-" not in redact("sk-proj-0123456789012345678900")
    assert "secret_demo" not in redact("OPENAI_API_KEY=secret_demo_asclii")


def test_forbid_private_tree(env):
    ws = Workspace(env.root.parent, env.home)
    with pytest.raises(Problem):
        ws.path("local/config.json")
    assert not any(name.startswith("local/") for name in ws.files())


def test_hardlink_rejected(env):
    original = env.root.parent / "outside.md"
    original.write_text("confidentiel")
    try:
        os.link(original, env.root / "link.md")
    except OSError as exc:
        if exc.errno in (errno.EPERM, errno.ENOTSUP):
            pytest.skip("Création de ce lien impossible sur le volume de test")
        raise
    with pytest.raises(Problem):
        env.ws.read("link.md")
    assert not list(env.ws.files())


def test_symlink_or_junction_rejected(env):
    link = env.root / "external"
    outside = env.root.parent / "other"
    outside.mkdir()
    (outside / "a.txt").write_text("secret")
    if os.name == "nt":
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "New-Item -ItemType Junction -Path ./external -Target ../other | Out-Null",
            ],
            cwd=env.root,
            check=True,
        )
    else:
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            if exc.errno in (errno.EPERM, errno.ENOTSUP):
                pytest.skip("Création de ce lien impossible sur le volume de test")
            raise
    with pytest.raises(Problem):
        env.ws.read("external/a.txt")
    assert not list(env.ws.files())
    if os.name == "nt":
        link.rmdir()
    else:
        link.unlink()


def test_conflict_prevents_partial_restore(env):
    one, _ = env.ws.preview("a", "A")
    two, _ = env.ws.preview("b", "B")
    env.ws.apply([one, two])
    (env.root / "a").write_text("modified")
    with pytest.raises(Problem, match="Conflit"):
        env.ws.apply([one, two], reverse=True)
    assert env.ws.read("b") == "B" and env.ws.read("a") == "modified"


def test_preserve_bom_and_crlf(env):
    file = env.root / "accentué.txt"
    file.write_bytes("été\r\nété\r\n".encode("utf-8-sig"))
    with pytest.raises(Problem):
        env.ws.edit(file.name, "été", "été 2")
    change, _ = env.ws.edit(file.name, "été", "hiver", True)
    env.ws.apply([change])
    assert file.read_bytes() == "hiver\r\nhiver\r\n".encode("utf-8-sig")
    env.ws.apply([change], reverse=True)
    assert file.read_bytes() == "été\r\nété\r\n".encode("utf-8-sig")


def test_edit_requires_read(env):
    (env.root / "a.py").write_text("a")
    args = {"path": "a.py", "content": "b"}
    with pytest.raises(Problem, match="Lis d’abord"):
        env.box.invoke("write_file", args, None)
    env.box.invoke("read_file", {"path": "a.py", "start": 1, "count": 20}, None)
    (env.root / "a.py").write_text("z")
    with pytest.raises(Problem):
        env.box.invoke("write_file", args, None)
    assert env.ws.read("a.py") == "z"


def test_git_diff_in_new_repo(env):
    def git(*args):
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=" + os.devnull,
                *args,
            ],
            cwd=env.root,
            check=True,
            capture_output=True,
        )

    git("init", "-b", "main")
    (env.root / "hello.txt").write_text("1")
    (env.root / "café.txt").write_text("2")
    (env.root / ".env").write_text("SECRET=keep-private")
    git("add", "hello.txt")
    diff = env.ws.diff()
    assert "+1" in diff and "+2" in diff and "keep-private" not in diff
    git("commit", "-m", "fixture")
    assert env.ws.branch() == "main"
    (env.root / "hello.txt").write_text("3")
    git("add", ".env")
    assert "keep-private" not in env.ws.diff()
    assert "+3" in env.ws.diff() and "+1" in env.ws.diff("head")


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell Windows")
@pytest.mark.parametrize("exe", ["powershell.exe", "pwsh.exe"])
def test_windows_process_encoding_and_exit(env, monkeypatch, exe):
    path = shutil.which(exe)
    if not path:
        pytest.skip("Hôte absent")
    monkeypatch.setattr(processes, "shell_exe", lambda: path)
    monkeypatch.setenv("OPENAI_API_KEY", "fake_0123456789")
    cmd = (
        "Write-Host 'Éléphant ✅'; Get-Location; Write-Output $env:OPENAI_API_KEY; "
        f"& '{sys.executable}' -c \"import sys;print('bar');print('err', file=sys.stderr);sys.exit(23)\""
    )
    output = env.jobs.start(cmd, env.root, 20)
    assert "Éléphant ✅" in output and "code 23" in output
    assert "fake_0123456789" not in output and "CLIXML" not in output
    assert "err" in output and "bar" in output and env.root.name in output


def test_background_only_owned_process(env):
    script = (
        "Start-Sleep -Seconds 30"
        if "sh" in Path(processes.shell_exe()).stem and os.name == "nt"
        else "sleep 30"
    )
    env.jobs.start(script, env.root, 20, background=True)
    with pytest.raises(Problem):
        env.jobs.stop("1")
    job = next(iter(env.jobs.jobs.values()))
    assert job.process.poll() is None
    assert env.jobs.stop(str(job.pid)) == 1 and job.process.poll() is not None


def test_shell_timeout(env):
    script = "Start-Sleep -Seconds 30" if os.name == "nt" else "sleep 30"
    started = time.monotonic()
    report = env.jobs.start(script, env.root, 1)
    assert "Délai" in report and time.monotonic() - started < 10
