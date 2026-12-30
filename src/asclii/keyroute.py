"""Parcours ordonné des clés, isolé par tour, y compris entre agents parallèles."""

from __future__ import annotations

from .common import Problem
from .models import validate_effort
from .provider import APIError


class KeyRoute:
    def __init__(self, primary, ui):
        self.clients = primary.chain
        self.ui = ui
        self.index = 0

    @property
    def current(self):
        return self.clients[self.index]

    def resume(self, signature, account):
        for i, client in enumerate(self.clients):
            if signature(client) == account:
                self.index = i
                return client
        raise Problem("Reprends la connexion et le projet d’origine pour continuer ce tour.")

    def advance(self, failure, model="", effort="auto"):
        if not failure.key_rejected:
            return False
        previous = self.index
        for i in range(previous + 1, len(self.clients)):
            candidate = self.clients[i]
            if candidate.provider == "vercel":
                try:
                    access = candidate.access()
                    # Une clé limitée ou de portée inconnue ne donne jamais le droit
                    # de débiter des crédits ordinaires avec une autre clé.
                    source = self.current.access(local=True)
                    if access.scope != "token-pass" and (not source or source.scope != "standard"):
                        self.ui.warn(f"Clé {i + 1} ignorée · repli payant non autorisé.")
                        continue
                    if model:
                        candidate.check_model(model)
                        validate_effort(model, effort, candidate)
                except Problem:
                    self.ui.warn(f"Clé {i + 1} ignorée · accès, modèle ou effort non confirmé.")
                    continue
            self.index = i
            self.ui.info(
                f"{candidate.name} · clé {previous + 1} refusée (HTTP {failure.status}), passage à la clé {i + 1}."
            )
            return True
        return False

    def catalog_client(self):
        try:
            self.current.access()
        except APIError as exc:
            if not self.advance(exc):
                raise
        return self.current

    def prepare(self, model, effort):
        if self.current.provider == "vercel":
            try:
                self.current.check_model(model)
            except APIError as exc:
                if not self.advance(exc, model, effort):
                    raise
        validate_effort(model, effort, self.current)
        return self.current

    def request(self, method, path, **kwargs):
        """Requêtes HTTP des outils média, avec des pièces jointes en mémoire."""
        while True:
            try:
                return self.current.request(method, path, **kwargs)
            except APIError as err:
                if method != "POST" or not self.advance(err):
                    raise
