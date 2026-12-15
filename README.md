# ASCLII

ASCLII est un terminal en français pour faire travailler des agents OpenAI sur un projet Windows. Il propose des sessions persistantes, la revue de code, des outils Git et PowerShell et un suivi local de la consommation.

**Windows x64** · **Python 3.12** · [Licence Apache 2.0](LICENSE)

![Accueil animé sur fond noir carmin dans PowerShell](docs/apercu.png)

[Référence des 116 commandes et 136 alias](docs/commandes.md) · [Extensions locales](docs/extensions.md) · [Installation et tests](docs/developpement.md)

## Installation depuis GitHub

Prévois Git, Python 3.12 x64 et PowerShell. Dans le dossier où tu souhaites installer ASCLII, lance les commandes suivantes.

```powershell
git clone https://github.com/mertioz/asclii.git
Set-Location asclii
.\install.ps1
.\asclii.cmd demo
```

La démonstration tourne sans clé API. Échap permet de la quitter. Le script crée un environnement Python isolé dans `.venv` et installe le lanceur dans un dossier utilisateur déjà présent dans le PATH, quand il en trouve un. La commande `.\asclii.cmd` reste disponible dans le dossier du dépôt.

## Premier essai

Ouvre PowerShell **dans le projet que tu veux analyser ou modifier**, puis lance la commande suivante.

```powershell
asclii
```

1. Tape `/connect` puis Entrée. Colle ta [clé API OpenAI](https://platform.openai.com/api-keys) **dans le champ masqué**, puis valide. La vérification demande la liste des modèles. Elle ne lance aucune génération.
2. Tape `/models`, filtre avec quelques lettres, utilise les flèches et confirme avec Entrée. `Échap` ferme le menu. `gpt-6.3-astra` est présélectionné sur une installation neuve.
3. Commence en lecture seule avec `/plan Explique le projet et indique comment lancer ses tests.` Cette demande utilise l’API et peut être facturée.
4. Passe à `/code` pour autoriser l’agent à proposer des modifications. Lis le diff ou la commande avant de répondre `o`. Une simple pression sur Entrée refuse l’action.

Si le lanceur global est indisponible, exécute `.\asclii.cmd -C "C:\Projets\Mon app"` depuis le dépôt en adaptant le chemin. Avec une version portable extraite, utilise `.\asclii.exe`. Tu peux aussi changer de dossier avec `/cd` dans ASCLII.

### Raccourcis

| Touche | Effet |
| --- | --- |
| `/` | Filtrer les commandes. `/help` ouvre le sélecteur et `/help all` affiche toute la liste. |
| `Tab` | Compléter la commande, le paramètre ou le chemin proposé. |
| `@` | Joindre un fichier, par exemple `@src/main.py` ou `@"mes notes.md"`. |
| `Alt+Entrée` | Insérer une nouvelle ligne. |
| `Ctrl+G` / `Ctrl+T` | Choisir le modèle ou le profil de l’agent. |
| `Ctrl+R` / `Ctrl+N` | Reprendre une discussion ou en ouvrir une nouvelle. |
| `Ctrl+O` | Copier la dernière réponse. |
| `Ctrl+C` | Annuler la saisie ou interrompre le suivi en cours. |
| `Page précédente` / `Page suivante` | Remonter ou redescendre dans une réponse et dans les listes. |
| `Fin` | Revenir en bas du fil. |
| `Ctrl+L` | Dégager l’écran et retrouver la fleur. La conversation est conservée. |
| `Ctrl+D` sur une ligne vide | Quitter. `/exit` fait de même. |

## Coût et contexte

Le **profil équilibré** est actif à l’installation. Il conserve le modèle sélectionné et son effort normal pour le code. L’historique retransmis est limité par défaut à 32 000 caractères. Quand il devient trop long, ASCLII le réduit par paliers sur ton PC et recherche les anciens passages utiles à la demande. Les contraintes, les fichiers modifiés et les derniers résultats sont prioritaires. Un résumé local peut omettre des détails. La transcription intégrale reste dans `/timeline` et les règles qui ne doivent jamais être oubliées peuvent être notées dans `AGENTS.md` ou `/memory`.

| Commande | Effet |
| --- | --- |
| `/context Vérifie le fichier @src/main.py` | Préparer localement une estimation de cette demande, sans l’envoyer. |
| `/usage` ou `/cost` | Voir les tokens mesurés, les lectures et écritures du cache, le coût estimé et les sous-agents. |
| `/usage last` | Examiner le dernier appel direct enregistré avec ses détails. |
| `/usage project` ou `/usage all` | Additionner les appels conservés localement, sans compter deux fois les agents. Dans PowerShell, `asclii usage` affiche le projet courant et `asclii usage --all` tous les dossiers. |
| `/quick Explique cette syntaxe` | Faire une demande API isolée, sans consignes du projet, historique ni outils. Elle n’est pas remise dans le contexte ordinaire. Les fichiers que tu joins explicitement restent fournis. |
| `/eco on` et `/eco off` | Passer au profil Éco ou revenir à l’équilibre par défaut. |
| `/budget 30` | Faire une pause après 30 réponses du modèle par exécution. La valeur initiale est de 50. |
| `/budget tokens 40000` | Définir un seuil de 40 000 tokens supplémentaires sur cette session. |
| `/budget usd 0.50` | Définir un seuil de 0,50 dollar supplémentaire selon l’estimation de la session. |
| `/budget off` | Retirer les seuils en tokens et en dollars. La limite du nombre d’appels reste en place. |
| `/config max_output_tokens 4096` | Limiter la sortie de chaque génération de texte. Cela inclut le raisonnement. La valeur `0` laisse le modèle gérer sa sortie. |

Les seuils sont vérifiés **entre les appels**. Une seule requête peut dépasser le seuil, notamment en mode Persistent. ASCLII ne peut pas garantir un plafond de facturation. Si un seuil est atteint, consulte `/usage`. Tu peux allouer une nouvelle tranche avec `/budget` puis reprendre avec `/continue`. Un seuil en dollars suspend les demandes vers un modèle sans tarif local. Les seuils monétaires et de tokens sont propres au fil, ils ne protègent pas les autres terminaux ni une nouvelle discussion.

### Profil Éco

`/eco on` réduit le plafond d’historique à 16 000 caractères, demande des réponses plus courtes aux modèles compatibles et réduit l’effort automatique à `low` quand il est accepté. Un effort choisi explicitement reste prioritaire. Persistent garde son fonctionnement natif. Le modèle sélectionné est conservé. Pour une petite question autonome, tu peux choisir un modèle plus économique uniquement pour cette commande avec `asclii quick -m luna "Explique la différence entre liste et tuple."` si ta clé y a accès.

En mode Éco, les grandes pièces jointes texte et les longues revues de code peuvent être envoyées par extraits pertinents lorsque l’agent dispose d’outils. D’autres passages du même résultat restent récupérables pendant le tour sans relancer la commande. Le niveau de détail des images et PDF est réduit sur les modèles compatibles. Reviens à `/eco off` pour une lecture exhaustive d’un fichier joint ou de petits éléments visuels. L’option `--eco` de PowerShell vaut pour le lancement courant. Les préférences du menu restent enregistrées.

Les salutations simples reçoivent une réponse du modèle avec un contexte minimal. Les outils de projet restent disponibles pour une vraie demande de travail. Les animations, la saisie et les commandes locales comme `/context` et `/usage` ne déclenchent aucune génération. Une demande identique effectuée par plusieurs alias d’un même agent est réunie. Après trois cycles d’outils équivalents sans progrès, ASCLII suspend le tour avant le prochain envoi.

### Garder une tâche longue en cours

ASCLII réduit les journaux avant leur premier envoi, conserve les erreurs et la fin des tests, et référence les résultats inchangés. Pour les modèles GPT-6 pris en charge, les instructions stables se trouvent au début du contexte pour faciliter la [réutilisation du cache](https://developers.openai.com/api/docs/guides/prompt-caching). Les taux réellement appliqués dépendent du fournisseur. Un identifiant de reprise n’annule pas le coût de l’historique [déjà envoyé](https://developers.openai.com/api/docs/guides/conversation-state).

Les réponses longues des modèles compatibles peuvent déclencher une [compaction OpenAI](https://developers.openai.com/api/docs/guides/compaction) à 96 000 tokens, ou 64 000 en mode Éco, avec des seuils adaptés aux petites fenêtres. Le fournisseur envoie alors un état chiffré compact. Aucun appel de résumé séparé n’est ajouté en tâche de fond par le CLI. La commande `/compact` reste locale. `/compact ai` demande explicitement une synthèse payante et évite de répéter cette synthèse si la discussion n’a pas changé.

Si la tâche peut attendre, `/background 2h Relis les dernières modifications` ou `/background 8h Prépare une analyse du projet` choisit une [fenêtre différée](https://developers.openai.com/api/docs/guides/background#use-discounted-completion-windows) au tarif Standard pour cette tâche. Les modèles éligibles incluent Astra 6.3, Astra 6.2, Sol 6.2, Terra 6.1 et Luna 6. Le délai vise la réponse initiale et peut inclure une file d’attente. Le service peut stocker temporairement la demande. `/window 2h` ou `/window 8h` applique ce choix aux prochains tours de la session, `/window soonest` le retire. `/fast on` et les fenêtres différées sont incompatibles. Les outils locaux ont besoin du CLI pour continuer.

### Lire les mesures

`/context` estime le volume de texte local à partir de sa taille UTF-8. Les images, le contenu chiffré et le formatage interne du modèle échappent à cette estimation. Les compteurs de `/usage` s’appuient sur les champs `usage` reçus. Les tokens de raisonnement sont déjà inclus dans la sortie et les lectures et écritures de cache sont comptées séparément. Les estimations en dollars utilisent le [barème public OpenAI](https://developers.openai.com/api/docs/pricing) du 15 décembre 2026 pour les modèles texte référencés. Elles peuvent inclure les recherches web facturables déclarées par le fournisseur. Les médias, options régionales, remises particulières, taxes et générations non confirmées peuvent manquer. [La consommation du projet](https://platform.openai.com/usage) est la référence.

## Couleurs et animations

Le thème initial **Carmin** associe un rouge foncé `#95152E` et un reflet `#E34354` sur un fond presque noir. La petite indication en haut à gauche correspond au dossier actif. Lance `asclii demo` dans PowerShell ou `/demo` dans ASCLII pour voir les animations en boucle, même sans clé ni connexion. Appuie sur Échap pour quitter l’aperçu.

### Choisir une palette avec /themes

Le sélecteur propose **96 palettes**, dont 48 nuances et 48 duos. Utilise les flèches pour voir le résultat sur le lys et sur tout le terminal. Tape quelques lettres pour filtrer, par exemple `duo` ou `velours`. Appuie sur Entrée pour appliquer, ou sur Échap pour revenir aux couleurs précédentes.

Pour créer ton duo, appuie sur **Tab**, sélectionne la couleur principale puis appuie sur Entrée pour choisir la secondaire. Tu peux aussi taper les deux codes hexadécimaux. Le choix reste enregistré pour les prochains lancements.

```text
/themes
/themes velours
/themes mix bordeaux or
/themes #70152c #edb15c
/themes secondary #c78fff
/themes save mon-duo
/themes mon-duo
/themes reset
```

`/themes current` affiche les deux encres utilisées. `/themes delete mon-duo` supprime uniquement une palette personnelle. `/theme` et `/themes` sont équivalents. Les aplats exacts apparaissent dans le sélecteur. Les couleurs du texte sont éclaircies pour préserver le contraste.

### Donner un objet à chaque phase

Le lys de l’accueil oscille sur une boucle continue de dix secondes. Les objets de réflexion changent automatiquement entre Saturne, le nœud, le papillon et l’atome. Dès les premiers mots, place à l’onde, à la double hélice ou au ruban. Le mouvement continue pendant les silences du flux et réagit aux nouveaux fragments. Un cristal tourne lors de l’exécution des outils. Le réglage `/thinking` de l’API est indépendant de l’animation.

Tape `/animations` pour accéder à la galerie des **neuf objets**. Tab change de phase, les flèches montrent un aperçu et Entrée valide le choix. Même un objet choisi individuellement continue de bouger. Les vitesses possibles sont `calme`, `normal` et `rapide`.

```text
/animations accueil fleur
/animations réflexion saturne
/animations réponse onde
/animations outils cristal
/animations calme
/animations réflexion auto
/animations reset
```

Si ta police ne rend pas les motifs en points, essaie `/tui ascii`. `/tui rich` restaure les motifs détaillés. `/tui plain` et les sorties destinées aux scripts restent sobres, sans animation. Les couleurs du profil Windows restent inchangées hors de l’application. `/pet` ajoute éventuellement une petite mascotte dans l’en-tête. `/keymap` affiche les raccourcis modifiables.

## Choisir un modèle

OpenAI est le premier et seul fournisseur intégré. Le catalogue est mis en cache localement 15 minutes par clé, organisation et projet. En l’absence de cache récent, `/models` consulte [GET /v1/models](https://developers.openai.com/api/reference/resources/models/methods/list) et garde chaque identifiant renvoyé pour ta clé et ton projet. Les identifiants personnalisés et les nouveaux modèles peuvent être saisis directement. L’accès peut varier selon le compte, le projet et l’API utilisée.

```text
/model gpt-6.3-astra
/effort high
/models search mini
/model info
/usage
```

`astra`, `sol`, `terra` et `luna` sont des raccourcis. Le choix interactif du modèle est conservé. Avec `asclii -m ...`, le choix vaut pour la session lancée. `/models cache` affiche le dernier inventaire connu et `/models refresh` le recharge. `/models all` consulte la [référence OpenAI](https://developers.openai.com/api/docs/models/all), y compris ses anciennes versions. L’inventaire hors ligne contient 110 modèles et 66 identifiants de versions au 15 décembre 2026. La présence d’un nom dans cette référence ne garantit aucun accès.

Les agents de code utilisent principalement Responses. Les modèles texte limités à Chat Completions ou Completions suivent leur propre interface. Les fonctions de chaque modèle dépendent de ses capacités. Un modèle spécialisé peut produire un fichier, une transcription, des vecteurs ou une classification. Un modèle futur inconnu est essayé sur Responses si sa famille ne permet pas de reconnaître un autre point d’accès.

### GPT-6.3 Astra et Persistent

Dans ASCLII, une commande suffit pour sélectionner le modèle et activer le mode.

```text
/model gpt-6.3-astra persistent
/goal Analyse les tests, corrige les erreurs et vérifie chaque correction.
```

Au démarrage, tu peux aussi utiliser `asclii --persistent`. Ce mode est **désactivé par défaut**. Il appelle le [raisonnement Persistent natif d’OpenAI](https://developers.openai.com/api/docs/guides/persistent-reasoning), en bêta, avec l’outil hébergé `clock`, le délai `24h` et sans effort fixe. C’est une limite de temps par tour. Le modèle peut finir plus tôt. Le coût et le temps de calcul peuvent augmenter. `/effort max` passe en effort fixe et `/persistent off` coupe le mode.

- **Suivre une tâche** avec `/status` et `/todos`. `/budget 20` règle une pause locale après 20 requêtes de génération par exécution de l’agent. La valeur initiale est de 50. Un appel individuel peut déjà consommer de nombreux tokens. Ce réglage ne fixe aucun plafond monétaire.
- **Détacher** dès le départ avec `/background suivi de ta demande`. Pendant le suivi d’une réponse distante, `Ctrl+C` rend la main au terminal. OpenAI peut continuer à facturer le calcul distant.
- **Reprendre** avec `/continue`. Après fermeture, tape `asclii resume --last` depuis le même dossier puis `/continue`. Tu peux aussi exécuter `asclii exec resume ID` pour reprendre directement un tour en attente. Conserve la même clé et le même projet OpenAI.
- **Arrêter** avec `/cancel`. Une réponse déjà terminée ne peut plus être annulée chez OpenAI. Les modifications locales antérieures restent disponibles pour `/undo`.
- **Fermeture de la console**. La requête déjà envoyée peut continuer chez OpenAI. Les lectures, écritures, approbations et commandes locales attendent que le CLI soit relancé. Les terminaux de `/bg` s’arrêtent quand ASCLII se ferme normalement.

Les tours ordinaires utilisent `store: false` sur Responses. Persistent et `/remote on` utilisent le [mode arrière-plan](https://developers.openai.com/api/docs/guides/background) avec stockage OpenAI, polling et reprise par identifiant. Le journal local conserve les résultats des outils. Après une coupure, une action dont le résultat est incertain n’est pas relancée automatiquement. Le retour des outils et leur attente comptent dans le délai. Un nouveau délai nécessite un nouveau tour.

## Choisir un agent

| Commande | Usage |
| --- | --- |
| `/code` | Développer, modifier et vérifier. |
| `/plan`, `/ask`, `/explore` | Préparer, expliquer ou cartographier en lecture seule. |
| `/debug`, `/test`, `/docs` | Corriger, tester ou documenter. |
| `/review` | Relire les changements Git en lecture seule. Accepte aussi `staged`, `turn`, `branch main`, un hash ou une PR avec GitHub CLI connecté. |
| `/orchestrator` | Coordonner le travail et proposer une délégation facturée séparément. |
| `/spawn explore Où est le serveur ?` | Lancer une analyse indépendante en lecture seule. |
| `/parallel plan,review Examine cette migration` | Lancer deux analyses simultanées et réunir leurs réponses. |
| `/btw Pourquoi ce choix ?` | Poser une question à part sur le contexte actuel. |
| `/subagents` | Rouvrir une discussion liée. |

`/agents` ouvre le sélecteur. Les agents lancés en parallèle sont isolés en lecture seule, jusqu’à cinq à la fois. Chaque agent consomme sa propre part de tokens. `/usage` présente le total local et les sous-totaux connus. [La consommation du projet OpenAI](https://platform.openai.com/usage) reste la référence pour la facturation. Désactive Persistent avant de lancer ces analyses parallèles.

## Travailler sans perdre les changements

```text
/init
/checkpoint depart
/code Ajoute un test pour le cas où le résultat est vide.
/diff turn
/review
/restore depart
```

`/init` écrit un fichier `AGENTS.md` s’il est absent. Les consignes à la racine du dossier sont relues à chaque nouvelle demande. `/diff` montre les changements Git et les fichiers non suivis lisibles. `/diff turn` fonctionne aussi hors dépôt. `/undo` retire un tour et rétablit ses éditions structurées. `/redo` les réapplique. `/restore` permet de revenir à un repère de la session. Si un fichier a changé entre-temps, la restauration s’arrête pour préserver l’édition externe.

**La restauration couvre les outils de fichiers de l’agent.** Les commandes PowerShell, Git, les créations manuelles comme `/init`, les exports, les appels MCP et les opérations distantes ont leurs propres effets. Un repère de session ne remplace pas une sauvegarde ou un commit.

- `/new` ouvre une discussion neuve. `/fork 3` repart du troisième tour dans une autre discussion.
- `/sessions` liste les fils du projet. `/sessions all` inclut les autres dossiers. `/timeline` affiche les échanges.
- `/compact` fabrique un résumé local par extraits en conservant la transcription. `/compact ai` demande une synthèse facturée à un agent de lecture.
- `/goal set objectif` enregistre un objectif sans appel immédiat. `/goal pause` suspend sa prise en compte dans les prochains tours et `/goal resume` lance la reprise. Un objectif actif est fourni au modèle jusqu’à `/goal done` ou `/goal clear`.
- `/cd` démarre un nouveau fil dans le dossier choisi. `/move` poursuit dans une copie du fil, avec l’historique d’édition lié au dossier initial.

## Autorisations et données

| Profil | Éditions de texte | PowerShell de l’agent |
| --- | --- | --- |
| `/permissions ask` · défaut | Diff et confirmation | Confirmation |
| `/permissions read` | Interdites | Interdit |
| `/permissions auto` | Création et édition dans le projet | Confirmation |
| `/permissions full` | Création et édition sans question | Exécution sans question avec tes droits Windows |

Le déplacement et la suppression structurés exigent toujours une confirmation. Les appels MCP et les hooks sont également soumis à confirmation. L’activation de `/auto-approve` équivaut au niveau `full` pour le terminal courant. `--full-auto` en ligne de commande correspond au niveau `auto`. Pour éviter toute ambiguïté, privilégie `--permissions ask`, `read` ou `auto`.

Les outils de fichiers vérifient les limites du projet, les chemins sensibles et les liens. Les recherches excluent également de nombreux dossiers générés et utilisent les fichiers `.gitignore`. **PowerShell s’exécute avec tes droits Windows et peut agir hors du dossier.** `/sandbox` et `/setup-default-sandbox` restreignent les outils de l’agent à la lecture structurée. Ils ne créent aucune machine virtuelle. Ne donne l’accès complet qu’à un projet et à des commandes de confiance.

- `/connect session` garde la clé en mémoire pour le processus courant. `/connect` utilise la protection DPAPI de ton compte Windows. `OPENAI_API_KEY` est également pris en charge et a priorité au prochain lancement. `/logout` supprime la clé du coffre local et laisse intacte la variable de ton PowerShell parent.
- Les données sont dans `%LOCALAPPDATA%\asclii`, ou dans `ASCLII_HOME` si tu le définis. Les corps de conversation et le journal sont chiffrés sous Windows. Les chemins de projet et métadonnées d’index, les réglages, modèles en cache, notes de mémoire et préréglages sont lisibles sur disque. Ne mets aucun secret dans les notes, hooks et modèles de texte.
- Les demandes, l’historique utile, les consignes, les pièces jointes et les résultats des outils utilisés sont transmis au fournisseur pour traiter le tour. Les filtres de secrets restent partiels. Vérifie les fichiers que tu joins. `/privacy` masque à l’affichage certains identifiants, e-mails, IP et chemins de profil Windows.
- Les fichiers de `/export` et la copie HTML de `/share` sont en clair. `/unshare` retire la copie locale intacte. `/feedback` écrit un diagnostic local. Aucun de ces raccourcis ne publie la discussion.

## Scripts PowerShell

```powershell
asclii doctor
asclii doctor --online
asclii models
asclii context "Analyse les changements"
asclii exec --eco --budget-usd 0.50 --max-steps 25 "Ajoute un test de non-régression."
asclii exec --window 8h --background "Relis le code du projet."
asclii usage --all
asclii exec --agent plan --read-only "Résume l'architecture du projet."
asclii exec -m gpt-6.3-astra --effort high -i "src\main.py" "Explique ce fichier."
asclii exec --permissions auto --json "Ajoute une doc courte à l'API."
asclii exec --quiet -o reponse.md "Rédige un résumé de l'application."
asclii exec --persistent --background "Relis le code et liste les tests manquants."
asclii exec resume --last
```

`--json` produit des événements JSON Lines. `answer` porte la réponse finale, `done` l’identifiant et les compteurs, `detached` la référence de reprise. `--quiet` imprime la réponse seule. En mode non interactif, les actions qui exigent un accord sont refusées. `-o` refuse de remplacer un fichier existant. Les sorties sont encodées en UTF-8. Utilise `asclii --help` et `asclii --list-commands` pour la référence locale.

## Médias et données

Ces commandes envoient une requête supplémentaire. Les fichiers créés ont un nom unique. En lecture seule, ils vont dans le sous-dossier `exports` des données utilisateur.

```text
/image Une icône abstraite en forme de feuille, en deux couleurs
/transcribe note.wav
/voice note.wav
/speak Merci pour ton aide
/embed Exemple de texte
/moderate Exemple de texte
```

`/voice` démarre la dictée au micro et place le texte obtenu dans le champ de saisie pour relecture. `/voice chat` effectue un échange vocal ponctuel. `/voice translate fr extrait.wav` traduit une piste. Les modes WebSocket par fichier attendent du WAV PCM mono 16 bits à 24 kHz. Les commandes de voix dépendent du périphérique, du modèle et des autorisations Windows. L’audio de sortie est synthétique. La transcription de fichier accepte aussi les formats usuels comme MP3 et M4A. [Guide des modèles audio](https://developers.openai.com/api/docs/guides/speech-to-text).

## Différences avec Codex et Kilo

Les noms et alias permettent de retrouver les habitudes de terminal. ASCLII s’authentifie auprès de l’API OpenAI avec ta clé. Les services de compte de Codex et Kilo restent séparés.

| Commandes | Comportement d’ASCLII |
| --- | --- |
| `/app`, `/share`, `/unshare` | Lecture et partage manuel d’une copie HTML locale. |
| `/apps`, `/plugins`, `/mcp` | Serveurs MCP configurés par toi et extensions Markdown locales. |
| `/remote`, `/daemon` | Suivi d’une réponse OpenAI en arrière-plan et gestion des processus de cette instance. |
| `/teams`, `/profile`, `/usage` | En-têtes et compteurs OpenAI. |
| `/ide`, `/editor` | Fichier joint ou sélection collée dans l’éditeur externe. |
| `/resume-codex`, `/resume-claude`, `/import` | Import des messages lisibles et compatibles. Les authentifications et les historiques d’outils ne sont pas importés. |
| `/daybreak` | Réglage Blue pour les projets OpenAI approuvés. Cette commande n’accorde aucun accès. |

Pour diagnostiquer un souci, commence par `/doctor`, puis `/warnings`. Une erreur 401 demande de vérifier la clé. Une erreur 403 ou un modèle absent peut venir des droits du projet. En cas de limite 429, contrôle les limites et la facturation du projet avant de relancer.
