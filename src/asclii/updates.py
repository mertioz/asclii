"""Mises à jour des distributions Windows et Linux. Aucun appel de modèle, aucun accès au dépôt local."""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
import truststore

from . import __version__, linux_install
from .common import Problem, load_json, new_child_env, write_json
from .processes import HIDDEN

REPO = "mertioz/asclii"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET = "asclii-setup-x64.exe"
DOWNLOAD = f"https://github.com/{REPO}/releases"
HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
INTERVAL = 6 * 3600
MAX_SIZE = 200 * 1024 * 1024


def version(text):
    if not isinstance(text, str) or not re.fullmatch(
        r"(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}", text, flags=re.ASCII
    ):
        raise Problem("Numéro de version stable invalide.")
    return tuple(int(part) for part in text.split("."))


def managed_root():
    """Un clone de développement et une archive portable ne doivent jamais être écrasés."""
    if linux_install.managed():
        return linux_install.installation_root()
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return None
    directory = Path(sys.executable).resolve().parent
    root = directory.parent.parent
    if (
        directory.name == __version__
        and directory.parent.name == "versions"
        and (root / "current.txt").is_file()
        and (root / "bin/asclii.exe").is_file()
    ):
        return root
    return None


def stable_number(data):
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise Problem("La version GitHub n’est pas une publication stable.")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise Problem("Étiquette GitHub incorrecte.")
    number = tag[1:]
    version(number)
    return number


@dataclass(frozen=True)
class Release:
    number: str
    url: str
    sha256: str
    size: int

    @classmethod
    def parse(cls, data):
        number = stable_number(data)
        tag = data["tag_name"]
        url = f"{DOWNLOAD}/download/{tag}/{ASSET}"
        assets = data.get("assets")
        if not isinstance(assets, list):
            raise Problem("Liste de fichiers GitHub indisponible.")
        matches = [a for a in assets if isinstance(a, dict) and a.get("name") == ASSET]
        if (
            len(matches) != 1
            or matches[0].get("browser_download_url") != url
            or matches[0].get("state") != "uploaded"
        ):
            raise Problem("Installateur Windows introuvable ou lien inattendu.")
        file = matches[0]
        size = file.get("size")
        digest = file.get("digest")
        if (
            type(size) is not int
            or not 0 < size <= MAX_SIZE
            or not isinstance(digest, str)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
        ):
            raise Problem("Taille ou empreinte SHA-256 absente ou invalide.")
        return cls(number, url, digest[7:], size)


def latest(client, *, linux=False):
    with client.stream("GET", LATEST, headers={"Accept": "application/vnd.github+json"}) as response:
        if response.status_code == 404:
            raise Problem("Aucune version stable publiée sur GitHub.")
        if response.status_code != 200:
            raise Problem(f"GitHub indisponible · HTTP {response.status_code}.")
        data = bytearray()
        for block in response.iter_bytes():
            data.extend(block)
            if len(data) > 1024 * 1024:
                raise Problem("Réponse GitHub trop grande.")
    try:
        payload = json.loads(data)
        return stable_number(payload) if linux else Release.parse(payload)
    except ValueError as exc:
        raise Problem("Réponse GitHub illisible.") from exc


def download(client, release, target, stop):
    """Limiter les redirections aux hôtes de fichiers GitHub et vérifier avant exécution."""
    url = httpx.URL(release.url)
    digest = hashlib.sha256()
    count = 0
    for _ in range(4):
        if (
            url.scheme != "https"
            or url.host not in HOSTS
            or url.port not in (None, 443)
            or url.userinfo
            or url.fragment
        ):
            raise Problem("Redirection GitHub refusée.")
        with client.stream("GET", url, headers={"Accept-Encoding": "identity"}, timeout=60) as response:
            if response.is_redirect and response.headers.get("location"):
                url = url.join(response.headers["location"])
                continue
            if response.status_code != 200:
                raise Problem(f"Téléchargement GitHub interrompu · HTTP {response.status_code}.")
            with target.open("xb") as file:
                for block in response.iter_bytes(256 * 1024):
                    if stop.is_set():
                        raise Problem("Téléchargement interrompu.")
                    count += len(block)
                    if count > release.size:
                        raise Problem("Taille du téléchargement incorrecte.")
                    digest.update(block)
                    file.write(block)
            if count != release.size or digest.hexdigest() != release.sha256:
                raise Problem("Empreinte SHA-256 incorrecte. Installation annulée.")
            return
    raise Problem("Trop de redirections GitHub.")


def activate(installer, root, number):
    # L'installateur conserve les fichiers utilisés par la session en cours.
    # Le lanceur lit current.txt au prochain démarrage.
    env = {k: v for k, v in new_child_env().items() if not k.startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    result = subprocess.run(
        [
            str(installer),
            "/VERYSILENT",
            "/NORESTART",
            "/SP-",
            "/SUPPRESSMSGBOXES",
            "/NOCLOSEAPPLICATIONS",
            "/NORESTARTAPPLICATIONS",
            f"/DIR={root}",
            f"/ASCLIIUPDATE={number}",
        ],
        cwd=installer.parent,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=HIDDEN,
        check=False,
    )
    if result.returncode or active_number(root) != number:
        raise Problem(f"Installation non confirmée (code {result.returncode}). Consulte /update status.")


def active_number(root):
    if not root:
        return __version__
    value = (root / "current.txt").read_text(encoding="utf-8-sig").strip()
    version(value)
    return value


@contextmanager
def _lock(path):
    """Verrou interprocessus libéré par le système, même en cas d'arrêt brutal."""
    with path.open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Problem("Une vérification est déjà en cours dans un autre terminal.") from exc
        yield


class Updates:
    def __init__(self, home, cfg, *, transport=None):
        self.home = home
        self.cfg = cfg
        self.root = managed_root()
        self.linux = linux_install.managed()
        self.state = home / "update.json"
        self.transport = transport
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = None

    @property
    def automatic(self):
        return bool(self.root and self.cfg.auto_update and os.getenv("ASCLII_NO_UPDATE") != "1")

    def read_state(self):
        try:
            state = load_json(self.state, {})
        except (Problem, OSError):
            return {}
        return state if isinstance(state, dict) else {}

    def status(self):
        state = self.read_state()
        rows = [("En cours", __version__), ("Source", REPO + " · versions stables")]
        if self.root:
            rows.append(("Au prochain démarrage", active_number(self.root)))
        rows.append(
            (
                "Automatique",
                "activé · toutes les 15 min (systemd)"
                if self.linux and self.automatic
                else "activé · toutes les 6 h"
                if self.automatic
                else "distribution portable ou source"
                if not self.root
                else "désactivé",
            )
        )
        if state.get("date"):
            rows += [
                ("Dernière vérification", str(state["date"])),
                ("Résultat", str(state.get("message", ""))),
            ]
        return rows

    def delay(self):
        stamp = self.read_state().get("checked")
        interval = 900 if self.linux else INTERVAL
        if type(stamp) in (float, int) and 0 <= time.time() - stamp < interval:
            return max(0, interval - (time.time() - stamp))
        return 0

    def due(self):
        return not self.delay()

    def check(self, *, install, automatic=False):
        with _lock((self.root if self.linux else self.home) / "update.lock"):
            if automatic and (not self.automatic or (not self.linux and not self.due())):
                return ""
            try:
                with httpx.Client(
                    headers={"User-Agent": f"asclii/{__version__}"},
                    timeout=httpx.Timeout(15, connect=6),
                    verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
                    follow_redirects=False,
                    transport=self.transport,
                ) as client:
                    message = self._check(client, install, automatic)
            except (OSError, ValueError, httpx.HTTPError, Problem) as ex:
                # Ne pas journaliser une URL signée de téléchargement ou une variable réseau.
                message = (
                    str(ex)
                    if isinstance(ex, Problem)
                    else f"Vérification indisponible · {type(ex).__name__}."
                )
                self.record(message, checked=automatic)
                raise Problem(message) from ex
            self.record(message, checked=self.root is not None and (install or "à jour" in message))
            return message

    def record(self, message, *, checked=True):
        write_json(
            self.state,
            {
                "checked": time.time() if checked else None,
                "date": datetime.now().astimezone().isoformat(timespec="minutes"),
                "message": message,
            },
        )

    def _check(self, client, install, automatic):
        current = active_number(self.root)
        release = latest(client, linux=self.linux)
        number = release if self.linux else release.number
        if version(number) <= max(version(current), version(__version__)):
            if current != __version__:
                return f"ASCLII {current} prêt · relance asclii pour l’utiliser."
            return f"ASCLII {current} est à jour."
        if not self.root:
            return f"ASCLII {number} disponible · installe la version Windows pour les mises à jour automatiques. {release.url}"
        if not install:
            return f"ASCLII {number} disponible · /update now pour l’installer."
        if self.linux:
            linux_install.install_version(
                self.root,
                number,
                cancelled=lambda: (
                    self.stop.is_set() or (automatic and not self.cfg.load(self.home).auto_update)
                ),
            )
            return f"ASCLII {number} prêt · relance asclii pour l’utiliser."
        with tempfile.TemporaryDirectory(prefix="asclii-update-") as directory:
            setup = Path(directory) / ASSET
            download(client, release, setup, self.stop)
            if self.stop.is_set() or (
                automatic and (not self.automatic or not self.cfg.load(self.home).auto_update)
            ):
                raise Problem("Mise à jour interrompue avant installation.")
            if version(active_number(self.root)) >= version(release.number):
                return "Mise à jour déjà installée."
            activate(setup, self.root, release.number)
        return f"ASCLII {release.number} prêt · relance asclii pour l’utiliser."

    def start(self, notify):
        if self.linux or not self.root or os.getenv("ASCLII_NO_UPDATE") == "1" or self.thread:
            return

        def monitor():
            while not self.stop.is_set():
                try:
                    if self.automatic and self.due():
                        message = self.check(install=True, automatic=True)
                        if message and "prêt" in message and not self.stop.is_set():
                            notify(message)
                except (Problem, OSError):
                    pass
                self.wake.wait(self.delay() or INTERVAL)
                self.wake.clear()

        self.thread = threading.Thread(target=monitor, name="asclii-update", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(0.25)
