# Installation, maintenance et tests

## Installation Windows et mises à jour

L’[installateur Windows x64](https://github.com/mertioz/asclii/releases/latest/download/asclii-setup-x64.exe) contient Python et les dépendances. Il installe le lanceur dans `%LOCALAPPDATA%\Programs\ASCLII\bin`, ajoute ce dossier au PATH de ton compte et crée des raccourcis dans le menu Démarrer. Relance PowerShell après l’installation. `Get-Command asclii -All` affiche les éventuels autres lanceurs. Si tu utilisais l’ancien lanceur de développement du dossier source, `.\uninstall.ps1` retire uniquement le lanceur reconnu par son chemin et son empreinte.

Pour installer depuis un clone, utilise `.\install.ps1` sans argument. Le script vérifie la publication stable sur GitHub puis contrôle la taille et l’empreinte SHA-256 du programme avant l’installation. La commande `asclii update status` affiche la version en cours et celle prévue au redémarrage du CLI.

Le lanceur transmet les arguments, le dossier courant, l’entrée et la sortie à la version indiquée dans `current.txt`. Les mises à jour isolent chaque version dans `versions\X.Y.Z`. L’exécutable doit réussir `--verify-install` avant la bascule. Les anciennes copies restent disponibles aux terminaux encore ouverts. Pour désinstaller l’édition standard, utilise **Paramètres Windows → Applications → Applications installées → ASCLII**. Les données utilisateur sont conservées dans un dossier distinct. Pour retirer les clés locales, utilise `/logout openai` et `/logout deepseek` au préalable.

## Installer une copie depuis les sources

Sur un clone du dépôt, l’installation télécharge les versions de `requirements.lock` depuis l’index Python configuré. Avec une archive hors ligne pour Windows x64 et Python 3.12 x64, le script utilise les distributions Python déjà présentes dans `wheels`.

```powershell
.\install.ps1 -LocalOnly
.\asclii.cmd --version
.\asclii.cmd doctor
```

`-LocalOnly` et `-Dev` utilisent un environnement `.venv` indépendant du programme installé. `-FromSource` conserve la possibilité de placer un lanceur de développement dans un dossier utilisateur déjà dans le PATH. Les éditions sources et portables consultent les mises à jour uniquement sur demande. Elles ne remplacent jamais le dépôt.

L’archive portable s’exécute après extraction complète. Garde le dossier `_internal` à côté de `asclii.exe`. Aucun Python externe n’est nécessaire pour le CLI portable. Les outils de ton projet, par exemple Git, Python, npm ou GitHub CLI, doivent être installés si tu souhaites les appeler.

Les installations depuis les sources incluent les outils `/cyber`, `/harness` et le pilote Playwright. La navigation utilise un exécutable Chromium présent sur la machine. `asclii --verify-install` lance le pilote sans ouvrir de navigateur. Les tests de navigation emploient une page HTTP locale et un profil temporaire. Sur Linux, le répertoire temporaire du navigateur doit prendre en charge les liens et sockets Unix.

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

## Construire une publication GitHub

Prévois Inno Setup 6 avec la langue française et le compilateur C# du .NET Framework fourni par Windows. Mets à jour la version dans `pyproject.toml`, `src/asclii/__init__.py`, `packaging/windows-version.txt` et `packaging/manual.html`. Régénère les guides puis compile la distribution en dossier. La commande `.\release.ps1` utilise le même environnement que `.\build.ps1` et produit les trois fichiers de publication dans `dist`.

```powershell
.\.venv\Scripts\python.exe .\packaging\guide.py
.\.venv\Scripts\python.exe .\packaging\manual.py
.\.venv\Scripts\python.exe -m pytest
.\build.ps1
.\release.ps1
```

Publie sous une étiquette stable `vX.Y.Z` sur `mertioz/asclii` avec `asclii-setup-x64.exe`, `asclii-windows-x64.zip` et `SHA256SUMS.txt`. Sous Windows, la mise à jour automatique utilise uniquement cet installateur. Le canal Linux `/update main` peut installer un commit du dépôt sans publication dès que le numéro de version augmente. La vérification s’appuie sur les [métadonnées de GitHub](https://docs.github.com/en/rest/releases/assets) et suppose que le dépôt de publication est fiable.

Pour un essai isolé de l’installateur, utilise `/ASCLIIISOLATED=1` avec `/DIR="chemin absolu vers un dossier de test neuf"`. Cette option évite les raccourcis, la modification du PATH et l’inscription aux applications installées. Définis `ASCLII_HOME` sur un dossier de test et `ASCLII_NO_UPDATE` à `1` pour des essais hors ligne.

## Architecture

| Fichier ou dossier | Responsabilité |
| --- | --- |
| `main.py`, `application.py` | Arguments PowerShell, orchestration et sessions d’agents. |
| `screen.py`, `editor.py`, `ui.py` | Console, saisie, raccourcis et événements JSON. |
| `palette.py`, `picker.py`, `views.py` | Palettes, choix des couleurs, menus et mise en page en cellules. |
| `motion.py`, `lys.art`, `idle.py`, `garden.py` | Animations paramétriques, cache du lys, délai de veille et métamorphoses. |
| `commands/` | Registre des commandes et alias, commun à l’aide, aux menus et au guide. |
| `provider.py`, `models.py`, `catalog.json` | HTTP OpenAI et DeepSeek, streaming, modèles et requêtes asynchrones. |
| `engine.py` | Tours d’agent, conservation des appels d’outils et reprise. |
| `efficiency.py`, `results.py` | Historique local, réduction des résultats, récupération à la demande et détection de répétitions. |
| `meter.py` | Compteurs OpenAI et DeepSeek, estimation des coûts et seuils de pause. |
| `updates.py`, `packaging/windows.iss`, `packaging/Launcher.cs` | Publication stable, installation par utilisateur et sélection de version. |
| `workspace.py`, `tools.py`, `processes.py` | Accès aux fichiers, Git, permissions et commandes PowerShell. |
| `state.py` | Sessions SQLite versionnées, préférences et chiffrement Windows DPAPI. |
| `extensions.py`, `context.py`, `media.py` | MCP, import, pièces jointes et API spécialisées. |

Le cache d’animation `src/asclii/lys.art` est produit par `python packaging/bloom.py` à partir des équations de `motion.py`. Il conserve 160 trames pour chacune des 20 hauteurs usuelles. La couleur est calculée au moment de l’affichage. Si le cache manque, le moteur recalcule les trames. `python packaging/guide.py` puis `python packaging/manual.py` régénèrent le catalogue et le guide local.

### Mesurer le contexte hors ligne

Lance `python packaging/benchmark.py` dans l’environnement de développement pour mesurer les octets UTF-8 des requêtes simulées. Ajoute `--eco` pour le profil Éco. Les chemins temporaires sont normalisés. Les fichiers lus sont les sources du CLI et des exemples de test. L’envoi HTTP et les commandes système sont simulés. Pour comparer deux révisions avec le même corpus, fixe `ASCLII_BENCH_FIXTURE` sur le même dossier `src/asclii` et `ASCLII_BENCH_SOURCE` sur le dossier `src` à tester.

L’option facultative `--tokens` utilise le paquet `tiktoken` et le vocabulaire `o200k_base`, dont la première initialisation peut télécharger les tables publiques. Ces comptes sur le JSON servent à comparer les versions. Ils ne représentent pas un relevé de facturation. Le CLI n’installe ni n’appelle ce paquet à l’exécution.

Pour des essais isolés, définis `ASCLII_HOME` dans le PowerShell dédié avant de lancer les commandes. Évite de pointer plusieurs copies de développement vers tes sessions réelles.
