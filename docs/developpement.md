# Installation, maintenance et tests

## Lanceur PowerShell

La commande `asclii` utilise l’environnement Python isolé du dossier source. Pour trouver le lanceur de ton compte, utilise `Get-Command asclii`. Il pointe vers la copie locale du projet. Les changements apportés à `src/asclii` sont chargés au prochain lancement.

Pour déplacer le projet, lance `.\uninstall.ps1` dans le dossier actuel, copie les sources sans `.venv` puis lance `.\install.ps1` dans le nouveau dossier. Le programme de désinstallation vérifie le chemin et l’empreinte du lanceur avant de le retirer. Il conserve les sources, l’environnement, les conversations et les identifiants. Utilise `/logout` d’abord si tu veux aussi retirer la clé enregistrée.

## Installer une copie depuis les sources

Sur un clone du dépôt, l’installation télécharge les versions de `requirements.lock` depuis l’index Python configuré. Avec une archive hors ligne pour Windows x64 et Python 3.12 x64, le script utilise les distributions Python déjà présentes dans `wheels`.

```powershell
.\install.ps1 -LocalOnly
.\asclii.cmd --version
.\asclii.cmd doctor
```

Omettre `-LocalOnly` permet d’installer la commande dans un répertoire utilisateur déjà présent dans le PATH. Si aucun répertoire compatible n’est disponible, le lanceur local reste utilisable. Le script ne modifie ni le registre du PATH ni le profil PowerShell. Le fichier d’une autre installation est préservé.

L’archive portable s’exécute après extraction complète. Garde le dossier `_internal` à côté de `asclii.exe`. Aucun Python externe n’est nécessaire pour le CLI portable. Les outils de ton projet, par exemple Git, Python, npm ou GitHub CLI, doivent être installés si tu souhaites les appeler.

## Développement

```powershell
.\install.ps1 -LocalOnly -Dev
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m ruff check src tests packaging
.\.venv\Scripts\python.exe -m ruff format --check src tests packaging
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe .\packaging\guide.py
```

L’option `-Dev` ajoute les outils de test et peut nécessiter un accès à l’index Python. Les tests fonctionnels emploient des répertoires temporaires, des clés fictives et un transport HTTP simulé. Le contrôle ConPTY lance une vraie console Windows. Le scénario de débogage lance Git et unittest dans un dépôt jetable. Aucun test automatisé ne requiert de clé réelle. Pour interroger le catalogue de ton compte après connexion, lance `asclii doctor --online`.

## Construire la version portable

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\build.ps1
.\dist\asclii\asclii.exe doctor
```

La commande `.\build.ps1 -SingleFile` accepte également une sortie en fichier unique. Le script prend les paramètres `-Python`, `-Destination` et `-Work`. Utilise une destination vide. La distribution locale n’est pas signée numériquement.

## Architecture

| Fichier ou dossier | Responsabilité |
| --- | --- |
| `main.py`, `application.py` | Arguments PowerShell, orchestration et sessions d’agents. |
| `screen.py`, `editor.py`, `ui.py` | Console, saisie, raccourcis et événements JSON. |
| `palette.py`, `picker.py`, `views.py` | Palettes, choix des couleurs, menus et mise en page en cellules. |
| `motion.py`, `lys.art` | Animations paramétriques et cache des trames du lys. |
| `commands/` | Registre des commandes et alias, commun à l’aide, aux menus et au guide. |
| `provider.py`, `models.py`, `catalog.json` | HTTP OpenAI, streaming, modèles et requêtes asynchrones. |
| `engine.py` | Tours d’agent, conservation des appels d’outils et reprise. |
| `efficiency.py`, `results.py` | Historique local, réduction des résultats, récupération à la demande et détection de répétitions. |
| `meter.py` | Compteurs OpenAI, estimation des coûts et seuils de pause. |
| `workspace.py`, `tools.py`, `processes.py` | Accès aux fichiers, Git, permissions et commandes PowerShell. |
| `state.py` | Sessions SQLite versionnées, préférences et chiffrement Windows DPAPI. |
| `extensions.py`, `context.py`, `media.py` | MCP, import, pièces jointes et API spécialisées. |

Le cache d’animation `src/asclii/lys.art` est produit par `python packaging/bloom.py` à partir des équations de `motion.py`. Il conserve 160 trames pour chacune des 20 hauteurs usuelles. La couleur est calculée au moment de l’affichage. Si le cache manque, le moteur recalcule les trames. `python packaging/guide.py` puis `python packaging/manual.py` régénèrent le catalogue et le guide local.

### Mesurer le contexte hors ligne

Lance `python packaging/benchmark.py` dans l’environnement de développement pour mesurer les octets UTF-8 des requêtes simulées. Ajoute `--eco` pour le profil Éco. Les chemins temporaires sont normalisés. Les fichiers lus sont les sources du CLI et des exemples de test. L’envoi HTTP et les commandes système sont simulés. Pour comparer deux révisions avec le même corpus, fixe `ASCLII_BENCH_FIXTURE` sur le même dossier `src/asclii` et `ASCLII_BENCH_SOURCE` sur le dossier `src` à tester.

L’option facultative `--tokens` utilise le paquet `tiktoken` et le vocabulaire `o200k_base`, dont la première initialisation peut télécharger les tables publiques. Ces comptes sur le JSON servent à comparer les versions. Ils ne représentent pas un relevé de facturation. Le CLI n’installe ni n’appelle ce paquet à l’exécution.

Pour des essais isolés, définis `ASCLII_HOME` dans le PowerShell dédié avant de lancer les commandes. Évite de pointer plusieurs copies de développement vers tes sessions réelles.
