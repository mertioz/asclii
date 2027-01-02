"""Installation Linux autonome. Seule la copie utilisateur reçoit les mises à jour."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

LAUNCHER = """#!/bin/sh
set -eu
umask 077
root="$HOME/.local/opt/asclii"
version=$(cat "$root/current.txt")
case "$version" in ''|*[!0-9.]*) exit 1 ;; esac
python="$root/versions/$version/venv/bin/python"
if [ "${1-}" = "--automatic-update" ]; then
    exec "$python" -I -m asclii.linux_install
fi
exec "$python" -I -m asclii "$@"
"""

SERVICE = """[Unit]
Description=Vérification des versions stables ASCLII

[Service]
Type=oneshot
ExecStart=%h/.local/bin/asclii --automatic-update
TimeoutStartSec=10min
UMask=0077
"""

TIMER = """[Unit]
Description=Vérifier les mises à jour ASCLII toutes les 15 minutes

[Timer]
OnCalendar=*-*-* *:00/15:00
AccuracySec=1s
Persistent=true

[Install]
WantedBy=timers.target
"""


def installation_root():
    return Path.home() / ".local/opt/asclii"


def managed():
    root = installation_root()
    prefix = Path(sys.prefix)
    return (
        sys.platform == "linux"
        and prefix.name == "venv"
        and prefix.parent.parent == root / "versions"
        and (root / "current.txt").is_file()
    )


def run(command, directory, *, timeout=180):
    # Aucun secret de l’environnement du terminal n’est requis pour un dépôt public.
    env = {
        "HOME": str(directory),
        "TMPDIR": str(directory),
        "PATH": "/usr/bin:/bin",
        "GIT_TERMINAL_PROMPT": "0",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_CACHE_DIR": "1",
    }
    try:
        proc = subprocess.run(
            command,
            cwd=directory,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=True,
            text=True,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise OSError(f"Échec de {Path(command[0]).name} pendant l’installation Linux.") from exc
    return proc.stdout.strip()


def project_version(manifest):
    from .common import Problem

    try:
        meta = tomllib.loads(manifest.decode("utf-8"))["project"]
        if meta["name"] != "asclii" or not isinstance(meta["version"], str):
            raise ValueError
        return meta["version"]
    except (KeyError, ValueError, TypeError) as exc:
        raise Problem("Manifeste pyproject.toml ASCLII invalide.") from exc


def installed_revision(root, number):
    try:
        return (root / "versions" / number / "revision.txt").read_text("ascii").strip()
    except FileNotFoundError:
        return None


def install_version(root, number, *, source=None, revision=None, cancelled=lambda: False):
    from .common import Problem, atomic_write

    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", number):
        raise Problem("Numéro de version invalide.")
    if revision is not None and (source is not None or not re.fullmatch("[a-f0-9]{40}", revision)):
        raise Problem("Révision Git invalide.")
    destination = root / "versions" / number
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".build-") as work:
        work = Path(work)
        project = work / "project"
        if revision is not None:
            from .updates import REPO

            # Ne jamais substituer une nouvelle tête de branche à la révision annoncée.
            run(["git", "init", "-q", str(project)], work)
            run(
                ["git", "fetch", "--depth=1", "--no-tags", f"https://github.com/{REPO}.git", revision],
                project,
            )
            if run(["git", "rev-parse", "FETCH_HEAD"], project) != revision:
                raise Problem("Révision récupérée différente de celle annoncée pour main.")
            run(["git", "checkout", "--detach", "--quiet", revision], project)
            if run(["git", "rev-parse", "HEAD"], project) != revision:
                raise Problem("Révision extraite différente de celle annoncée pour main.")
        elif source is None:
            from .updates import REPO

            run(
                [
                    "git",
                    "clone",
                    "--depth=1",
                    "--branch",
                    "v" + number,
                    f"https://github.com/{REPO}.git",
                    str(project),
                ],
                work,
            )
            # Une branche et un tag de même nom pourraient diverger.
            if run(["git", "rev-parse", "HEAD"], project) != run(
                ["git", "rev-parse", f"refs/tags/v{number}^{{commit}}"], project
            ):
                raise Problem("La révision téléchargée ne correspond pas au tag GitHub.")
        else:
            shutil.copytree(
                source / "src/asclii",
                project / "src/asclii",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            for name in ("pyproject.toml", "README.md", "LICENSE"):
                shutil.copyfile(source / name, project / name)
        if project_version((project / "pyproject.toml").read_bytes()) != number:
            raise Problem("La version du projet ne correspond pas à la version annoncée.")
        if cancelled():
            raise Problem("Mise à jour interrompue avant installation.")
        destination.mkdir()
        python = str(destination / "venv/bin/python")
        try:
            run([str(Path(sys.executable).resolve()), "-I", "-m", "venv", str(destination / "venv")], work)
            run([python, "-I", "-m", "pip", "install", "--no-input", str(project)], work, timeout=300)
            if run([python, "-I", "-m", "asclii", "--verify-install"], work) != "asclii " + number:
                raise Problem("La nouvelle version a échoué au test de démarrage.")
            run(
                [
                    python,
                    "-I",
                    "-c",
                    "from asclii.linux_install import managed; from asclii.models import PROVIDERS; "
                    "assert 'vercel' in PROVIDERS",
                ],
                work,
            )
            run([python, "-I", "-m", "asclii", "-p", "vercel", "models"], work)
            if (root / "current.txt").exists() and (
                Path.home() / ".config/systemd/user/asclii-mobile.service"
            ).exists():
                run([python, "-I", "-c", "import asclii.mobile_link"], work)
            if cancelled():
                raise Problem("Mise à jour interrompue avant activation.")
            if revision:
                atomic_write(destination / "revision.txt", (revision + "\n").encode("ascii"))
            atomic_write(root / "current.txt", (number + "\n").encode())
        except BaseException:
            shutil.rmtree(destination)
            raise


def install_source(root, number):
    """Installer aussi depuis un clone plus récent, sans rétrograder une version déjà active."""
    import fcntl

    root.mkdir(parents=True, exist_ok=True)
    with (root / "update.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pointer = root / "current.txt"
        if pointer.exists():
            active = pointer.read_text("ascii").strip()
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", active):
                raise SystemExit("Version locale illisible.")
            if tuple(map(int, active.split("."))) >= tuple(map(int, number.split("."))):
                return
        install_version(root, number, source=Path(__file__).resolve().parents[2])


def install():
    from . import __version__

    os.umask(0o077)
    root = installation_root()
    launcher = Path.home() / ".local/bin/asclii"
    units = Path.home() / ".config/systemd/user"
    files = {
        launcher: LAUNCHER,
        units / "asclii-update.service": SERVICE,
        units / "asclii-update.timer": TIMER,
    }
    for path, content in files.items():
        if path.is_symlink() or path.exists() and path.read_text() != content:
            raise SystemExit(f"Fichier existant non remplacé · {path}")
    install_source(root, __version__)
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("x") as stream:
                stream.write(content)
    launcher.chmod(0o700)
    for args in (["daemon-reload"], ["enable", "--now", "asclii-update.timer"]):
        subprocess.run(["systemctl", "--user", *args], check=True)
    print(f"ASCLII installé · {launcher}")


def automatic_update():
    from .common import Problem
    from .state import Settings, data_home
    from .updates import Updates

    if not managed():
        raise SystemExit("Installation Linux non reconnue.")
    home = data_home()
    home.mkdir(parents=True, exist_ok=True)
    updater = Updates(home, Settings.load(home))
    try:
        if updater.automatic:
            print(updater.check(install=True, automatic=True))
    except Problem as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    automatic_update()
