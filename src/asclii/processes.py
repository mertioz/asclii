"""PowerShell et gestion explicite des processus de la session."""

from __future__ import annotations

import base64
import codecs
import ctypes
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from .common import Problem, new_child_env, redact, safe_text

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def shell_exe():
    if os.name != "nt":
        return shutil.which("pwsh") or shutil.which("bash") or "/bin/sh"
    return shutil.which("pwsh.exe") or os.path.join(
        os.environ.get("SYSTEMROOT", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe"
    )


def shell_args(script: str) -> list[str]:
    path = shell_exe()
    if Path(path).stem.lower() not in ("pwsh", "powershell"):
        return [path, "-c", script]
    if not script.strip() or "\0" in script:
        raise Problem("Commande PowerShell vide ou incorrecte.")
    wrapped = (
        r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'Stop'
try {
    & {
"""
        + script
        + r"""
    } 6>&1 5>&1 4>&1 3>&1 | Out-String -Stream -Width 280 | ForEach-Object { [Console]::WriteLine($_) }
    if ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }
} catch {
    [Console]::Error.WriteLine(($_ | Out-String -Width 280))
    exit 1
}
"""
    )
    encoded = base64.b64encode(wrapped.encode("utf-16le")).decode("ascii")
    if len(encoded) > 31000:
        raise Problem("Commande trop longue pour Windows. Crée un script dans le projet.")
    return [
        path,
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-OutputFormat",
        "Text",
        "-EncodedCommand",
        encoded,
    ]


def stop_tree(proc: subprocess.Popen, force=False):
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            path = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
            subprocess.run(
                [str(path), "/T", "/F", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
                creationflags=HIDDEN,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL if force else signal.SIGTERM)
        proc.wait(timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


class Job:
    def __init__(self, cmd: str | list[str], cwd: Path, timeout: int):
        self.command = cmd if isinstance(cmd, str) else subprocess.list2cmdline(cmd)
        self.cwd = cwd
        self.started = time.monotonic()
        self.timeout = timeout
        self.note = ""
        self.text = ""
        self.total = 0
        self.process = subprocess.Popen(
            shell_args(cmd) if isinstance(cmd, str) else cmd,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**new_child_env(), "PYTHONIOENCODING": "utf-8"},
            creationflags=HIDDEN,
            start_new_session=os.name != "nt",
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.timer = threading.Timer(timeout, self.stop, args=(f"Délai de {timeout} s dépassé",))
        self.timer.daemon = True
        self.timer.start()

    def _read(self):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        with self.process.stdout as out:
            while data := out.read1(8192):
                block = decoder.decode(data)
                self.total += len(block)
                self.text = (self.text + block)[-48000:]
            self.text += decoder.decode(b"", final=True)

    @property
    def pid(self):
        return self.process.pid

    def stop(self, note="Arrêt demandé"):
        self.timer.cancel()
        if self.process.poll() is None:
            self.note = note
            stop_tree(self.process)
        self.reader.join(1.0)

    def report(self, limit=22000):
        code = self.process.poll()
        if code is not None:
            self.timer.cancel()
            self.reader.join(0.5)
        status = "actif" if code is None else f"code {code}"
        prefix = f"PID {self.pid} · {status} {self.note}".rstrip()
        if self.total > limit:
            prefix += " · sortie tronquée"
        return prefix + "\n" + safe_text(redact(self.text[-limit:])).strip()

    def wait(self, preview=None):
        try:
            if preview is None:
                self.process.wait()
            else:
                last = None
                while self.process.poll() is None:
                    if self.text and self.total != last:
                        last = self.total
                        preview(self.text[-1600:])
                    try:
                        self.process.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
        except BaseException:
            self.stop()
            raise
        return self.report()


class Jobs:
    def __init__(self):
        self.jobs: dict[int, Job] = {}
        self.enabled = True

    def start(
        self, cmd: str | list[str], cwd: Path, timeout: int, *, background=False, preview=None
    ) -> str:
        if background and not self.enabled:
            raise Problem("Tâches en arrière-plan désactivées. /daemon start")
        if len([j for j in self.jobs.values() if j.process.poll() is None]) >= 8:
            raise Problem("Huit terminaux sont déjà actifs. Consulte /ps.")
        job = Job(cmd, cwd, timeout)
        if background:
            self.jobs[job.pid] = job
            return job.report()
        return job.wait(preview)

    def select(self, arg=""):
        if not arg or arg == "all":
            return list(self.jobs.values())
        if not arg.isdigit() or int(arg) not in self.jobs:
            raise Problem("Ce PID ne correspond à aucun processus lancé dans ce terminal.")
        return [self.jobs[int(arg)]]

    def active(self):
        return any(job.process.poll() is None for job in tuple(self.jobs.values()))

    def stop(self, arg=""):
        jobs = self.select(arg)
        for job in jobs:
            job.stop()
            self.jobs.pop(job.pid, None)
        return len(jobs)


def keep_awake(on: bool):
    if on and os.name != "nt":
        raise Problem("Le maintien en éveil est réservé à Windows.")
    if os.name == "nt":
        flags = 0x80000000 | int(on)
        if not ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(flags)):
            raise Problem("Windows a refusé la demande de maintien en éveil.")


# Klipper est disponible sur Plasma même sans wl-clipboard. Le texte passe par
# stdin pour ne jamais figurer dans la ligne de commande du processus.
_KLIPPER = """
import dbus, sys
service = dbus.SessionBus().get_object("org.kde.klipper", "/klipper")
service.setClipboardContents(sys.stdin.buffer.read().decode("utf-8"),
                             dbus_interface="org.kde.klipper.klipper")
"""


def clipboard(text: str):
    data = text.encode("utf-8")
    if os.name == "nt":
        program = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "clip.exe"
        args = [str(program)]
        data = text.encode("utf-16le")
    elif program := shutil.which("pbcopy") or shutil.which("wl-copy"):
        args = [program]
    elif "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "") and Path("/usr/bin/python3").is_file():
        args = ["/usr/bin/python3", "-IB", "-c", _KLIPPER]
    elif program := shutil.which("xclip"):
        args = [program, "-selection", "clipboard"]
    elif program := shutil.which("xsel"):
        args = [program, "--clipboard", "--input"]
    else:
        raise Problem("Presse-papiers indisponible. Utilise la sélection du terminal ou /export.")
    try:
        subprocess.run(
            args,
            input=data,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            creationflags=HIDDEN,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise Problem("Échec de la copie. Utilise la sélection du terminal ou /export.") from exc
