# Transférer les clés d’ASCLII vers un autre système

Dans un terminal interactif, tape `/keys list` pour voir les identifiants locaux, l’ordre et la source des clés. Les clés complètes sont réservées au fichier déverrouillé.

| Commande | Résultat |
| --- | --- |
| `/keys export` | Une archive contenant les listes OpenAI, DeepSeek et Vercel. |
| `/keys vercel export` | La liste Vercel uniquement. Le même filtre fonctionne avec `openai` et `deepseek`. |
| `/keys export "Mes sauvegardes/Mes clés.zip"` | Un fichier à cet emplacement dans le projet courant du PC. Un fichier existant est conservé. |

Depuis le shell, la commande équivalente est `asclii keys export`. Saisis un mot de passe unique et long (16 caractères minimum) deux fois dans le champ masqué. Garde-le dans un gestionnaire de mots de passe. ASCLII ne peut pas le récupérer. Les champs masqués restent nécessaires même avec `/permission full`.

Le PC enregistre le ZIP dans le sous-dossier `exports` des données ASCLII par défaut. Sous Linux, il s’agit de `~/.local/share/asclii/exports`. Sur Android, ouvre **Options → Clés API → Exporter en ZIP chiffré**. Après la création sur le PC, tu peux aussi enregistrer l’archive chiffrée dans **Téléchargements/ASCLII**.

L’export reprend les clés du coffre, les variables d’environnement et les clés temporaires disponibles dans le processus qui lance la commande. Une clé présente uniquement dans une autre fenêtre doit être exportée depuis cette fenêtre. L’application Android utilise le processus de la liaison mobile. Les clés identiques sont dédoublonnées au sein de chaque fournisseur. Une nouvelle connexion avec `/connect` place la clé choisie en tête et conserve les autres. Le retrait d’une clé de la liste reste possible avec `/keys remove N`.

## Format de l’archive

L’archive ZIP utilise le chiffrement WinZip AES-256 et la compression Deflate. Ouvre-la avec 7-Zip ou une bibliothèque compatible ZIP AES. Le fichier unique `asclii-keys.json` est encodé en UTF-8. **Une fois déchiffré, il contient les véritables clés API en clair**. Ne le joins pas à une conversation et ne le publie pas dans Git.

Dans cet exemple fictif, seule la liste Vercel contient des clés.

```json
{
  "format": "asclii-keys",
  "version": 1,
  "providers": {
    "openai": [],
    "deepseek": [],
    "vercel": [
      {"priority": 1, "id": "vercel-1111111111111111", "api_key": "EXEMPLE_PREMIERE_CLE"},
      {"priority": 2, "id": "vercel-2222222222222222", "api_key": "EXEMPLE_DEUXIEME_CLE"}
    ]
  }
}
```

Chaque tableau est ordonné. La priorité `1` est essayée en premier chez ce fournisseur. `id` est le repère local de `/usage keys`. Seul `api_key` sert à s’authentifier. Un export ciblé omet les autres fournisseurs. Aucun modèle, historique, secret d’appairage ou paramètre de session n’est requis pour lire le JSON.

## Exemple d’import Python sans fichier en clair sur disque

Le programme suivant utilise [pyzipper](https://pypi.org/project/pyzipper/). Il renvoie une liste de clés par fournisseur sans les afficher. Adapte ensuite le stockage à ton système et vérifie les droits de chaque clé avant de l’utiliser.

```python
import getpass
import json
import pyzipper


def lire_cles(chemin):
    mot_de_passe = getpass.getpass("Mot de passe du ZIP  ").encode("utf-8")
    with pyzipper.AESZipFile(chemin) as archive:
        contenu = archive.read("asclii-keys.json", pwd=mot_de_passe)
    document = json.loads(contenu)
    if document.get("format") != "asclii-keys" or document.get("version") != 1:
        raise ValueError("Format non pris en charge")
    return {
        fournisseur: [
            ligne["api_key"] for ligne in sorted(lignes, key=lambda ligne: ligne["priority"])
        ]
        for fournisseur, lignes in document["providers"].items()
    }
```
