"""Entrées du terminal et horloge de veille, sans surveiller le bureau Windows."""

from __future__ import annotations

import time

from prompt_toolkit.keys import Keys

TIMEOUT = 10 * 60


class Idle:
    def __init__(self):
        self.last = time.monotonic()
        self.since = None

    @property
    def active(self):
        return self.since is not None

    def reset(self, now):
        self.last = now
        self.since = None

    def tick(self, now, available):
        if not available:
            self.reset(now)
        elif not self.active and now - self.last >= TIMEOUT:
            self.since = now


def _movement(key):
    if key.key == Keys.WindowsMouseEvent:
        return key.data.startswith("NONE;MOUSE_MOVE;")
    if key.key == Keys.Vt100MouseEvent:
        # X10, SGR et urxvt. Le bit 32 distingue un mouvement d'un clic.
        data = key.data[2:]
        try:
            if data.startswith("M"):
                code = ord(data[1]) - 32
            elif data.startswith("<"):
                code = int(data[1:].partition(";")[0])
            else:
                code = int(data.partition(";")[0]) - 32
            return bool(code & 32) and (code & 3) == 3
        except (ValueError, IndexError):
            return True
    return False


class ActivityInput:
    """Déléguer la console à prompt_toolkit. Intercepter la frappe avant les raccourcis."""

    def __init__(self, source, board):
        self.source = source
        self.board = board

    def __getattr__(self, name):
        return getattr(self.source, name)

    def read_keys(self):
        return self.filter(self.source.read_keys())

    def flush_keys(self):
        return self.filter(self.source.flush_keys())

    def filter(self, keys):
        result = []
        for key in keys:
            if key.key in (Keys.CPRResponse, Keys.Ignore):
                result.append(key)
                continue
            if _movement(key):
                continue
            was_asleep = self.board.idle.active
            now = time.monotonic()
            self.board.idle.reset(now)
            if was_asleep:
                self.board.start_time = now
                self.board.poke()
                # Préserver le premier caractère (ou le collage) mais ne jamais
                # valider, effacer ou fermer le brouillon en réveillant le terminal.
                if key.key != Keys.BracketedPaste and not (len(key.key) == 1 and key.key.isprintable()):
                    continue
            result.append(key)
        return result
