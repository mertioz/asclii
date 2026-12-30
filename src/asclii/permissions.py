"""Règles communes aux commandes locales, aux outils de l’agent et au téléphone."""


class ApprovalExpired(Exception):
    """Le téléphone n’a pas répondu avant l’expiration de la demande."""


MODES = {
    "ask": "Confirmer les éditions, suppressions et commandes shell",
    "auto": "Éditer les fichiers automatiquement · confirmer le shell, les déplacements et suppressions",
    "full": "Tout autoriser sans confirmation, y compris les suppressions, le shell et MCP",
    "read": "Lecture seule pour l’agent · aucun shell ni outil externe",
}


def automatic(mode: str, action: str) -> bool:
    return mode == "full" or (mode == "auto" and action == "file")
