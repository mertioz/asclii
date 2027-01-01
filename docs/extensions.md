# Personnaliser ASCLII

## Installer un plugin avec l’IA

Tape `/plugins add` puis donne la source ou décris ce que tu veux obtenir. Le modèle actif travaille sur une copie locale du fichier ou du dossier. Il peut aussi utiliser le shell pour récupérer une URL ou décompresser une archive. Pour un plugin conçu pour un autre logiciel, il adapte les fonctionnalités au terminal. Le résultat dépend des outils, des dépendances et des services disponibles.

**L’option `--i` permet de préciser les consignes d’installation.** Écris-les en dernier. Sans cette option, le modèle choisit la méthode. Le rappel visible pendant la saisie ne fait pas partie de la commande envoyée.

```text
/plugins add ~/Téléchargements/outil.zip
/plugins add "mon dossier/outil" --i Installe les dépendances dans le plugin et expose /bilan
/plugins add https://example.org/outil.zip --i Utilise la version Linux
/plugins add Crée une commande /lignes qui compte les lignes du fichier indiqué
/plugins update lignes --i Ignore les lignes vides
/plugins disable lignes
/plugins enable lignes
/plugins
```

Remplace l’URL d’exemple et le nom du plugin par les tiens. Tu peux aussi sélectionner un fichier avec `@` ou joindre un texte avec `/mention`. `/plugins` affiche le modèle, le dossier d’installation et les plugins actifs. Les autres terminaux ouverts peuvent les charger avec `/reload`.

Le modèle doit prendre en charge les outils. Les appels utilisent la clé, les limites et le budget de la session. Les modifications et les commandes exécutables suivent `/permission`. Pendant une pause, `/continue` reprend le brouillon. Une fois installé, le plugin reste dans les données du compte et s’applique à tous les projets. `/undo` ne le désinstalle pas. Utilise `/plugins disable nom` pour le désactiver.

## Commandes exécutables

Un plugin peut associer les fichiers Markdown décrits plus bas à des programmes locaux. Pour créer la commande `/saluer`, place ces deux fichiers dans le même dossier de plugin.

**asclii.json**

```json
{
  "commands": {
    "saluer": ["python3", "$PLUGIN_DIR/saluer.py", "$ARGUMENTS"]
  }
}
```

**saluer.py**

```python
import sys

print("Bonjour " + sys.argv[1])
```

Sur un PC disposant de `python3`, `/saluer Marie Dupont` affiche `Bonjour Marie Dupont` sans appel IA. Le modèle peut aussi utiliser ce programme avec son outil `run_plugin` lorsqu’il a les droits d’exécution.

Chaque tableau contient le programme puis ses arguments. Le processus démarre dans le projet courant. ASCLII remplace `$PLUGIN_DIR` par le dossier installé et transmet `$ARGUMENTS` en un seul argument, espaces compris. Les commandes Markdown des plugins peuvent elles aussi référencer `$PLUGIN_DIR`.

## Dans un projet

ASCLII peut lire les répertoires `.asclii` et `.agents` situés à la racine du dossier actif. Les noms utilisent des lettres minuscules, des chiffres, des tirets, des points ou des traits de soulignement. Après un changement, lance `/reload`.

```text
mon-projet/
  AGENTS.md
  .asclii/
    agents/
      pedagogue.md
    commands/
      explique-module.md
    skills/
      documentation/
        SKILL.md
```

- **Agent**. Écris par exemple « Explique le code à un débutant et cite les fichiers » dans `agents/pedagogue.md`. `/agent pedagogue` active ce profil. Les profils personnalisés chargés depuis Markdown sont en lecture seule.
- **Commande**. Mets `Explique le module $ARGUMENTS avec un exemple.` dans `commands/explique-module.md` puis utilise `/explique-module facturation`. Le texte est envoyé à l’agent. Un fichier Markdown du projet ne déclenche pas directement un script PowerShell.
- **Compétence**. Place les instructions dans `skills/documentation/SKILL.md` puis utilise `/skills documentation` pour les joindre au prochain tour ou `/skills documentation Rédige le guide.` pour les envoyer immédiatement.
- **Conventions**. `AGENTS.md`, dans la racine active, est relu à chaque nouveau tour. Le fichier est limité à 15 000 caractères dans les consignes.

## Pour tous les projets

Le dossier utilisateur par défaut est `~/.local/share/asclii` sous Linux et `$env:LOCALAPPDATA\asclii` sous Windows. `/doctor` affiche le chemin utilisé. Il contient `config.json` et, selon l’utilisation, `agents`, `commands`, `skills`, `plugins`, `memory`, `models` et `shares`.

Un plugin local est un dossier `plugins/nom` contenant les mêmes sous-dossiers Markdown ou un fichier `asclii.json` et ses programmes. `/plugins` indique les extensions détectées. Active-les avec `/plugins enable nom` et désactive-les avec `/plugins disable nom`. Les noms intégrés restent prioritaires.

```text
/presets add bilan /status
/bilan
/presets add doc-courte Écris une documentation concise de $ARGUMENTS
/doc-courte la fonction de recherche
/memory add Dans ce projet, utiliser pytest.
/memory
/memory remove 1
```

Les préréglages sont communs aux projets. Les notes de mémoire sont liées au dossier actif. Elles restent en clair et sont intégrées aux demandes quand `/memory on` est actif.

## MCP

Le client gère l’initialisation, l’inventaire et l’appel d’outils sur les transports [stdio et HTTP du protocole MCP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports). Les connexions sont explicites, par terminal et par projet. Changer de dossier ferme les serveurs précédemment connectés.

```text
/mcp add local ["python.exe","C:\\Outils\\mon_serveur.py"]
/mcp connect local
/mcp tools
/mcp call local echo {"value":"bonjour"}
/mcp disconnect local
/mcp remove local
```

Remplace les noms d’outils et les chemins par ceux de ton serveur. Les paramètres du serveur local restent des arguments séparés. Le transport HTTP accepte une URL HTTPS ou une adresse de boucle locale. Si ton serveur demande un jeton Bearer, utilise le nom d’une variable d’environnement dédiée, déjà définie dans le terminal parent.

```text
/mcp add equipe https://example.org/mcp
/mcp login equipe EQUIPE_MCP_TOKEN
/mcp connect equipe
/mcp logout equipe
```

`example.org` est un exemple à remplacer. La connexion à un serveur peut lancer un programme local ou transmettre des données. Les outils MCP restent indisponibles pour un agent en lecture seule. La commande `/mcp login` associe le nom d’une variable au serveur. Elle n’ouvre aucun flux OAuth.

## Hooks

```text
/hooks add before git status --short
/hooks enable before
/hooks add after python -m pytest -q
/hooks enable after
/hooks
/hooks disable after
```

Un hook ajouté est inactif au départ. En mode interactif, pour les profils pouvant écrire, chaque exécution exige un accord. Les hooks peuvent s’appliquer dans plusieurs dossiers. Contrôle le dossier courant avant d’accepter.
