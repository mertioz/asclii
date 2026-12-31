"""Export portable des clés de modèles. Le JSON en clair reste en mémoire."""

from __future__ import annotations

import io
import json
from datetime import datetime
from pathlib import Path
from secrets import token_hex

from .common import Problem, atomic_write, short_path, unquote
from .models import PROVIDERS
from .provider import usage_id

MEMBER = "asclii-keys.json"


def hierarchy(store, provider=None):
    """Même ordre que la bascule API, sans tester la disponibilité des clés."""
    groups = {}
    for name in (provider,) if provider else PROVIDERS:
        vault = store.vaults[name]
        if vault.override == "" and vault.stamp() is not None:
            raise Problem(f"Coffre {PROVIDERS[name]} inaccessible. Vérifie le trousseau avant l’export.")
        groups[name] = vault.keys()
    return groups


def list_keys(app, provider=None):
    rows = []
    for name, keys in hierarchy(app.store, provider).items():
        vault = app.store.vaults[name]
        for position, key in enumerate(keys, 1):
            rows.append((PROVIDERS[name], position, usage_id(name, key), vault.location(key)))
        if not keys:
            rows.append((PROVIDERS[name], "—", "Aucune clé", "—"))
    app.ui.table(("Fournisseur", "Priorité", "Identifiant local", "Source"), rows, kind="keys")
    app.ui.info("La priorité 1 est la première clé essayée chez chaque fournisseur.")


def create_archive(groups, password):
    import pyzipper

    document = {
        "format": "asclii-keys",
        "version": 1,
        "providers": {
            name: [
                {"priority": i, "id": usage_id(name, key), "api_key": key} for i, key in enumerate(keys, 1)
            ]
            for name, keys in groups.items()
        },
    }
    raw = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    secret = password.encode("utf-8")
    with io.BytesIO() as data:
        with pyzipper.AESZipFile(data, "w", compression=pyzipper.ZIP_DEFLATED) as archive:
            archive.setpassword(secret)
            archive.setencryption(pyzipper.WZ_AES, nbits=256)
            archive.writestr(MEMBER, raw)
        with pyzipper.AESZipFile(data, "r") as check:
            info = check.getinfo(MEMBER)
            if not (info.flag_bits & 1) or check.read(MEMBER, pwd=secret) != raw:
                raise Problem("Vérification de l’archive impossible.")
        return data.getvalue()


def export_keys(app, provider=None, filename=""):
    groups = hierarchy(app.store, provider)
    count = sum(map(len, groups.values()))
    if not count:
        raise Problem("Aucune clé à exporter. Utilise /keys add.")
    if filename:
        name = unquote(filename)
        if not name.lower().endswith(".zip"):
            raise Problem("Donne un nom en .zip ou utilise /keys export sans argument.")
        basename = Path(name).name
        # Le préfixe de nos archives est exclu des lectures de l’agent.
        # Valider le répertoire comme d’habitude, puis la destination exclusive.
        if basename.lower().startswith("asclii-keys-"):
            app.ws.path(str(Path(name).parent))
            path = app.ws.path(name, private=True)
        else:
            path = app.ws.path(name)
        if path.exists():
            raise Problem("Ce fichier existe déjà. Choisis un autre nom.")
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = app.store.home / "exports" / f"asclii-keys-{stamp}-{token_hex(3)}.zip"

    scope = PROVIDERS[provider] if provider else "Tous les fournisseurs"
    password = app.ui.ask(
        f"{scope} · {count} clé(s) complètes, y compris les clés temporaires et d’environnement.\n"
        "Mot de passe du ZIP · 16 caractères minimum",
        secret=True,
    )
    if not password:
        return
    if len(password.strip()) < 16:
        raise Problem("Utilise un mot de passe unique d’au moins 16 caractères.")
    if any(password == key for keys in groups.values() for key in keys):
        raise Problem("Utilise un mot de passe distinct des clés API.")
    confirm = app.ui.ask("Confirme le mot de passe du ZIP", secret=True)
    if not confirm:
        return
    if password != confirm:
        raise Problem("Les mots de passe diffèrent. Aucun fichier créé.")
    archive = create_archive(groups, password)
    try:
        atomic_write(path, archive, exclusive=True)
    except FileExistsError as exc:
        raise Problem("Ce fichier existe déjà. Choisis un autre nom.") from exc
    app.ui.ok(f"{count} clé(s) · ZIP AES-256 enregistré sur le PC · {short_path(path)}")
    app.ui.info(f"Après déverrouillage, {MEMBER} contient les clés en clair. Garde ce fichier privé.")
    app.ui.offer_archive(path, archive)
