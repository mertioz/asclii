"""Essais du vrai terminal Windows. Aucun appel réseau dans ces scénarios."""

from __future__ import annotations

import os
import re
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="ConPTY Windows uniquement")


class Terminal:
    def __init__(self, tmp_path, argv, *, colors=False, columns=110):
        import pyte
        from winpty import PtyProcess

        self.screen = pyte.Screen(columns, 36)
        self.stream = pyte.Stream(self.screen)
        self.consumed = 0

        self.raw = ""
        self.cursor = 0
        env = {
            **os.environ,
            "TERM": "xterm-256color",
            "PYTHONUTF8": "1",
            "ASCLII_HOME": str(tmp_path / "data"),
            "ASCLII_NO_UPDATE": "1",
        }
        for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ASCLII_DEBUG", "NO_COLOR", "PYTHONPATH"):
            env.pop(key, None)
        if not colors:
            env["NO_COLOR"] = "1"
        if Path(argv[0]) == Path(sys.executable):
            env["PYTHONPATH"] = str(Path(__file__).parents[1] / "src")
        self.p = PtyProcess.spawn(argv, cwd=str(tmp_path), env=env, dimensions=(36, columns))
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            while data := self.p.read(8192):
                self.raw += data
        except (OSError, EOFError):
            return

    def send(self, value):
        self.cursor = len(self.raw)
        self.p.write(value)

    @property
    def text(self):
        return re.sub(r"\x1b\][^\x07]*\x07|\x1b\[[\d;?]*[ -/]*[@-~]", "", self.raw[self.cursor :]).replace(
            "\r", ""
        )

    def snapshot(self):
        end = len(self.raw)
        self.stream.feed(self.raw[self.consumed : end])
        self.consumed = end
        return "\n".join(self.screen.display)

    def expect(self, fragment, timeout=12):
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            if fragment in self.snapshot() or fragment in self.text:
                break
            time.sleep(0.04)
        else:
            raise AssertionError(f"Texte attendu {fragment!r}, écran {self.snapshot()[-1500:]!r}")
        time.sleep(0.14)

    def wait_screen(self, condition, timeout=10):
        """Valider l'état affiché et non un texte déjà présent dans la liste précédente."""
        deadline = time.monotonic() + timeout
        last = ""
        while self.p.isalive() and time.monotonic() < deadline:
            last = self.snapshot()
            if condition(last):
                return last
            time.sleep(0.045)
        raise AssertionError(f"Écran attendu non atteint. Dernier rendu {last[-1600:]!r}")

    def close(self):
        if self.p.isalive():
            self.p.terminate(force=True)

    def done(self):
        self.send("/exit\r")
        deadline = time.monotonic() + 8
        while self.p.isalive() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not self.p.isalive()
        assert "Traceback" not in self.raw


def test_masked_login_stream_and_approval(tmp_path):
    terminal = Terminal(tmp_path, [sys.executable, str(Path(__file__).with_name("console_fixture.py"))])
    try:
        terminal.expect("Décris ta tâche")
        terminal.send("/connect\r")
        terminal.expect("Clé API")
        terminal.send("test-asclii-key-0123456789\r")
        terminal.expect("2 modèles visibles")
        assert "test-asclii-key-0123456789" not in terminal.raw
        terminal.send("Écris un fichier de test\r")
        terminal.expect("Autoriser ?")
        assert not (tmp_path / "bonjour.txt").exists()
        terminal.send("o\r")
        terminal.expect("Modification vérifiée")
        assert (tmp_path / "bonjour.txt").read_text("utf-8") == "Bonjour depuis le terminal."
        terminal.send("/undo\r")
        terminal.expect("Autoriser ?")
        terminal.send("o\r")
        terminal.expect("Tour annulé")
        assert not (tmp_path / "bonjour.txt").exists()
        terminal.send("/logout\r")
        terminal.expect("Clé locale supprimée")
        terminal.done()
    finally:
        terminal.close()


def test_deepseek_connect_pick_and_restart(tmp_path):
    argv = [sys.executable, str(Path(__file__).with_name("console_fixture.py"))]
    term = Terminal(tmp_path, argv, colors=True)
    try:
        term.expect("Décris ta tâche")
        term.send("/connect deepseek\r")
        term.expect("Clé API")
        term.send("test-deepseek-key-0123456789\r")
        term.wait_screen(
            lambda s: "DeepSeek connecté" in s and "deepseek-flash" in s and "Décris ta tâche" in s
        )
        term.send("/models\r")
        term.expect("Modèles DeepSeek")
        term.send("pro\r")
        term.wait_screen(lambda s: "deepseek-v4-pro" in s and "Décris ta tâche" in s)
        term.send("Test de la connexion\r")
        term.expect("Réponse simulée avec Pro")
        term.wait_screen(lambda s: "15 tok" in s and "Décris ta tâche" in s)
        assert "test-deepseek-key" not in term.raw
        term.done()
    finally:
        term.close()
    term = Terminal(tmp_path, argv, colors=True)
    try:
        term.expect("Décris ta tâche")
        assert "deepseek-v4-pro" in term.snapshot() and "● DeepSeek" in term.snapshot()
        term.send("/provider openai\r")
        term.wait_screen(lambda s: "○ OpenAI" in s and "gpt-6.3-astra" in s and "Décris ta tâche" in s)
        term.send("/logout deepseek\r")
        term.expect("Clé locale supprimée")
        term.done()
        assert not (tmp_path / "data" / "deepseek.dpapi").exists()
    finally:
        term.close()


def test_terminal_palette_and_colors(tmp_path):
    target = os.getenv("ASCLII_TEST_EXE")
    argv = [target] if target else [sys.executable, "-m", "asclii"]
    terminal = Terminal(tmp_path, argv, colors=True)
    try:
        terminal.expect("Décris ta tâche")
        assert re.search(r"\x1b\[[0-9;]*38;2;", terminal.raw)
        terminal.send("/mo")
        terminal.expect("Choisir un modèle")
        terminal.send("\t")
        time.sleep(0.35)
        terminal.send("\r")
        terminal.expect("Modèles OpenAI")
        terminal.send("astra")
        terminal.expect("1 / 3")
        terminal.send("\r")
        terminal.wait_screen(
            lambda screen: (
                "1050k" in screen and "Décris ta tâche" in screen and "Modèles OpenAI" not in screen
            )
        )
        terminal.send("/theme\r")
        terminal.expect("Carmin")
        terminal.send("lagon")
        terminal.expect("Lagon")
        terminal.send("\r")
        terminal.wait_screen(lambda screen: "Thème · lagon" in screen and "Décris ta tâche" in screen)
        terminal.send("/permissions read\r")
        terminal.expect("Lecture seule")
        terminal.send("/persistent on\r")
        terminal.expect("24 h")
        terminal.done()
    finally:
        terminal.close()


def _geometry(terminal):
    terminal.snapshot()
    return tuple("".join(c for c in line if 0x2800 <= ord(c) <= 0x28FF) for line in terminal.screen.display)


def test_live_objects_continue_during_stream_gaps(tmp_path):
    terminal = Terminal(
        tmp_path, [sys.executable, str(Path(__file__).with_name("console_fixture.py"))], colors=True
    )
    try:
        terminal.expect("Décris ta tâche")
        frame1 = _geometry(terminal)
        time.sleep(0.48)
        assert _geometry(terminal) != frame1
        terminal.send("/connect\r")
        terminal.expect("Clé API")
        terminal.send("test-asclii-key-0123456789\r")
        terminal.expect("2 modèles visibles")
        terminal.send("Comment vas-tu vérifier le correctif ?\r")
        terminal.expect("Réflexion")
        frame2 = _geometry(terminal)
        time.sleep(0.4)
        assert frame2 != _geometry(terminal)
        terminal.expect("Réponse")
        terminal.expect("je vérifie")
        frame3 = _geometry(terminal)
        time.sleep(0.44)
        assert frame3 != _geometry(terminal)
        assert "test ciblé" not in terminal.snapshot()
        terminal.expect("48 tok")
        assert "fichiers modifiés" in terminal.snapshot()
        assert "test-asclii-key" not in terminal.raw
        terminal.done()
    finally:
        terminal.close()


def test_change_two_colors_then_reopen(tmp_path):
    import json

    target = os.getenv("ASCLII_TEST_EXE")
    argv = [target] if target else [sys.executable, "-m", "asclii"]
    term = Terminal(tmp_path, argv, colors=True, columns=96)
    try:
        term.expect("Décris ta tâche")
        term.send("/themes\r")
        term.expect("Principale")
        term.send("\t")
        time.sleep(0.18)
        term.send("#902235\r")
        term.expect("#902235")
        term.send("#769fff\r")
        term.expect("Thème · personnel")
        term.send("/themes\r")
        term.expect("Principale")
        term.send("ambre")
        term.expect("Ambre")
        term.send("\x1b")
        term.expect("Décris ta tâche")
        term.done()
    finally:
        term.close()
    cfg = json.loads((tmp_path / "data" / "config.json").read_text("utf-8"))
    assert cfg["theme"] == "personnel" and cfg["palettes"]["personnel"] == ["#902235", "#769fff"]
    term = Terminal(tmp_path, argv, colors=True, columns=96)
    try:
        term.expect("Décris ta tâche")
        term.send("/themes current\r")
        term.expect("#769fff")
        assert "#902235" in term.snapshot()
        term.done()
    finally:
        term.close()


def test_resizes_while_animation_runs(tmp_path):
    target = os.getenv("ASCLII_TEST_EXE")
    term = Terminal(
        tmp_path, [target] if target else [sys.executable, "-m", "asclii"], colors=True, columns=105
    )
    try:
        term.expect("Décris ta tâche")
        term.screen.resize(lines=21, columns=58)
        term.p.setwinsize(21, 58)
        time.sleep(0.65)
        term.send("/themes\r")
        term.expect("Carmin")
        before = _geometry(term)
        time.sleep(0.55)
        assert before != _geometry(term)
        term.send("\x1b")
        term.expect("Décris ta tâche")
        term.screen.resize(lines=39, columns=140)
        term.p.setwinsize(39, 140)
        term.wait_screen(
            lambda screen: (
                "Décris ta tâche" in screen and sum(0x2800 <= ord(c) <= 0x28FF for c in screen) > 90
            )
        )
        assert any(_geometry(term))
        term.send("/animations réponse\r")
        term.expect("Automatique")
        term.send("helice\r")
        term.expect("Réponse · helice")
        term.done()
    finally:
        term.close()


def test_interrupt_and_return_to_home(tmp_path):
    term = Terminal(
        tmp_path,
        [sys.executable, str(Path(__file__).with_name("console_fixture.py"))],
        colors=True,
        columns=95,
    )
    try:
        term.expect("Décris ta tâche")
        term.send("/connect\r")
        term.expect("Clé API")
        term.send("test-asclii-key-0123456789\r")
        term.expect("2 modèles visibles")
        term.send("Comment vas-tu vérifier le correctif ?\r")
        term.expect("Réflexion")
        term.send("\x03")
        term.expect("interrompue", timeout=6)
        term.send("\x0c")
        time.sleep(0.5)
        assert any(_geometry(term))
        term.send("/demo\r")
        term.expect("Aperçu local")
        term.send("\x1b")
        term.expect("Décris ta tâche")
        term.done()
    finally:
        term.close()


def test_economy_controls_without_network(tmp_path):
    target = os.getenv("ASCLII_TEST_EXE")
    term = Terminal(
        tmp_path, [target] if target else [sys.executable, "-m", "asclii"], colors=True, columns=110
    )
    try:
        term.expect("Décris ta tâche")
        for cmd, expected in [
            ("/eco on", "Éco activé"),
            ("/context Salut", "isolée sans outils"),
            ("/budget usd 0.50", "0,50000 $"),
            ("/usage", "Appels avec réponse"),
        ]:
            term.send(cmd + "\r")
            visible = term.wait_screen(
                lambda frame, expected=expected: expected in frame and "Décris ta tâche" in frame
            )
            assert "Traceback" not in visible
        assert re.search(r"Appels avec réponse\s+0", visible)
        term.done()
    finally:
        term.close()


def test_idle_preview_after_messages_and_mouse_wake(tmp_path):
    target = os.getenv("ASCLII_TEST_EXE")
    term = Terminal(tmp_path, [target] if target else [sys.executable, "-m", "asclii"], colors=True)

    def only_garden(screen):
        return all(c.isspace() or 0x2800 <= ord(c) <= 0x28FF for c in screen) and len(screen.strip()) > 100

    try:
        term.expect("Décris ta tâche")
        term.send("/provider deepseek\r")
        term.wait_screen(lambda s: "○ DeepSeek" in s and "deepseek-flash" in s and "Décris ta tâche" in s)
        term.send("/usage\r")
        term.expect("Appels avec réponse")
        term.wait_screen(
            lambda s: (
                "Appels avec réponse" in s
                and "Décris ta tâche" in s
                and any(0x2800 <= ord(c) <= 0x28FF for c in s)
            )
        )
        before = _geometry(term)
        time.sleep(0.55)
        assert before != _geometry(term)
        term.send("/veille\r")
        initial = term.wait_screen(only_garden)
        term.wait_screen(lambda s: only_garden(s) and s != initial)
        term.send("xy")
        term.wait_screen(lambda s: "❯ xy" in s and "Appels avec réponse" in s)
        term.send("\x03")
        term.wait_screen(lambda s: "Décris ta tâche" in s)
        term.send("/veille\r")
        term.wait_screen(only_garden)
        term.screen.resize(lines=27, columns=78)
        term.p.setwinsize(27, 78)
        time.sleep(0.6)
        term.wait_screen(only_garden)
        term.send("\x1b[<0;17;4M\x1b[<0;17;4m")
        term.wait_screen(lambda s: "Décris ta tâche" in s and "DeepSeek" in s)
        term.done()
    finally:
        term.close()
