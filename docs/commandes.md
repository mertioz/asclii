# Commandes ASCLII

Le terminal propose **118 commandes** et **12 alias**. Tape / pour filtrer, puis Tab pour compléter. La commande /help nom affiche la syntaxe détaillée.

Les crochets signalent les arguments facultatifs. Les commandes personnelles s’ajoutent à cette liste.

## Système

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/doctor [online]` | Vérifier l’installation ou tester l’accès au catalogue | `/debug-config` |
| `/exit` | Quitter et conserver la session | `/q` |
| `/feedback [commentaire]` | Créer un ZIP de diagnostic local, sans conversation ni clé | — |
| `/help [nom \| recherche]` | Voir les commandes et chercher par mot-clé | — |
| `/reload` | Relire la configuration, les agents, commandes et compétences | — |
| `/update [status \| check \| now \| on \| off \| main \| stable]` | Vérifier ou installer la dernière version depuis GitHub | — |
| `/warnings [clear]` | Voir les derniers avertissements de ce terminal | — |

## Fournisseurs

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/budget [nombre \| tokens N \| usd montant \| off]` | Régler les pauses par appels, tokens et coût estimé de cette session | — |
| `/connect [openai \| deepseek \| vercel] [session \| status \| --stdin]` | Connecter OpenAI, DeepSeek ou Vercel AI Gateway en saisie masquée | — |
| `/continu [on \| off \| status \| pause \| renew \| demande]` | Poursuivre et vérifier une tâche sur ce PC pendant 24 h au maximum | — |
| `/daybreak [blue \| off \| status]` | Choisir le programme OpenAI autorisé pour le projet | — |
| `/eco [on \| off \| status]` | Réduire le contexte et l’effort automatique sans changer de modèle | — |
| `/effort [niveau]` | Régler l’effort du modèle | `/variant` |
| `/fast [on \| off]` | Activer le niveau de service Fast facturé par OpenAI | — |
| `/keys [openai \| deepseek \| vercel] [list \| add [session] \| move N M \| remove N \| test \| export [fichier.zip]]` | Lister, ordonner et exporter les clés API par fournisseur | — |
| `/logout [openai \| deepseek \| vercel]` | Oublier la clé du fournisseur choisi | — |
| `/model [identifiant [effort] \| list \| all \| info \| refresh \| search texte]` | Choisir un modèle ou parcourir le catalogue de la clé | `/models` |
| `/persistent [on \| off \| status]` | Activer le raisonnement Persistent natif d’Astra | — |
| `/profile [openai \| deepseek \| vercel]` | Voir le fournisseur et la connexion | — |
| `/provider [openai \| deepseek \| vercel]` | Choisir OpenAI, DeepSeek ou Vercel AI Gateway | — |
| `/remote [on \| off]` | Exécuter les tours Responses en arrière-plan chez OpenAI | — |
| `/status` | Afficher le contexte et les réglages de la session | — |
| `/teams [org-id [proj_id] \| reset]` | Choisir les en-têtes organisation et projet OpenAI | `/project` |
| `/usage [last \| all \| project \| key [identifiant] \| keys]` | Voir le coût indicatif, les tokens et les lectures et écritures du cache | `/cost` |
| `/window [soonest \| 2h \| 8h]` | Choisir une fenêtre différée OpenAI pour les tâches compatibles | — |

## Agents

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/agent [profil] [tâche]` | Choisir un profil et lui confier une tâche | — |
| `/ask [question]` | Poser une question sans modifier le projet | — |
| `/background [2h \| 8h] demande` | Détacher une tâche en mode continu ou chez OpenAI | — |
| `/code [objectif]` | Développer et vérifier les changements | — |
| `/debug [problème]` | Reproduire et corriger un problème | — |
| `/docs [objectif]` | Activer la rédaction de documentation | — |
| `/explore [question]` | Explorer les fichiers et les dépendances en lecture seule | — |
| `/goal [objectif \| status \| pause \| resume \| done \| clear]` | Démarrer un objectif suivi et le conserver entre les tours | — |
| `/harness [run scénario.json \| numéro \| export fichier.json]` | Voir les actions, contrôles et erreurs du tour | — |
| `/orchestrator [objectif]` | Développer et répartir le travail entre des sous-agents | — |
| `/parallel agent1,agent2 tâche` | Lancer des analyses indépendantes en parallèle | — |
| `/plan [objectif]` | Planifier en lecture seule | — |
| `/quick question` | Poser une question isolée sans outils, historique ni consignes de projet | — |
| `/redteaming [objectif]` | Conduire la campagne d’évaluation adverse locale | `/redteam` |
| `/review [uncommitted \| staged \| branch base \| commit \| PR] [consignes]` | Relire un diff Git, une branche, un commit ou une PR | — |
| `/side [question]` | Poser une question dans une branche de lecture isolée | — |
| `/spawn profil tâche` | Lancer un agent de lecture dans une nouvelle discussion | — |
| `/subagents [id]` | Retrouver et ouvrir les agents lancés depuis ce fil | — |
| `/terminal [profil demande \| liste JSON \| -]` | Lancer des sous-agents ASCLII dans des terminaux séparés | — |
| `/test [objectif]` | Confier la validation à l’agent de tests | — |
| `/todos` | Retrouver le dernier plan présenté par l’agent | — |
| `/web [on \| off \| demande]` | Activer la recherche web ou lancer une recherche ponctuelle | — |

## Projet

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/assess [objectif \| cibles \| note cible résultat constat \| issue cible constats énoncé \| retest grief \| attest [objectif] \| export rapport.json]` | Campagne d’évaluation adverse locale et griefs vérifiés | — |
| `/bg commande` | Lancer une commande shell en arrière-plan | — |
| `/cd chemin` | Ouvrir un autre dossier ou y déplacer la discussion | `/move` |
| `/context [demande à simuler]` | Estimer localement le prochain contexte et voir sa répartition | — |
| `/cyber [action [chemin] [--option nom ou fichier] [--out rapport.json]]` | Inventaires et rapports de sécurité locaux | — |
| `/daemon [start \| stop \| status]` | Contrôler les processus d’arrière-plan de cette instance | — |
| `/diff [turn \| head \| staged \| branch base]` | Afficher les changements Git ou les éditions du dernier tour | — |
| `/drop [chemin \| all]` | Retirer une ou toutes les pièces jointes | — |
| `/editor [ébauche]` | Composer un message dans l’éditeur externe | — |
| `/files [motif]` | Parcourir les fichiers du projet | — |
| `/git [status \| log \| diff]` | Voir l’état Git ou les derniers commits | — |
| `/ide [chemin]` | Joindre un fichier ou la sélection de l’éditeur externe | — |
| `/init` | Créer un fichier AGENTS.md adapté au projet | — |
| `/mention [chemin]` | Joindre un fichier au prochain message | — |
| `/ps [pid]` | Voir les processus lancés par ASCLII et leur sortie | — |
| `/pwd` | Afficher le dossier actif | — |
| `/read chemin` | Afficher un fichier texte numéroté | — |
| `/search texte` | Chercher du texte dans le projet | — |
| `/shell commande` | Exécuter une commande shell explicite | — |
| `/stop [pid \| all]` | Arrêter les terminaux lancés ici | — |
| `/worktree [list \| add nom \| open chemin]` | Lister, ouvrir ou créer un worktree Git | — |

## Sessions

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/archive` | Archiver la discussion active | — |
| `/cancel` | Annuler une tâche en attente, y compris chez OpenAI | — |
| `/checkpoint [nom \| list \| remove nom]` | Poser un repère avant une série d’éditions | — |
| `/compact [local \| ai]` | Réduire le contexte actif en conservant la transcription | — |
| `/copy [code \| numéro \| session]` | Copier la dernière réponse ou un bloc de code | — |
| `/delete` | Supprimer la conversation locale | — |
| `/export [fichier.md \| fichier.json]` | Exporter les messages en Markdown ou JSON | — |
| `/fork [numéro du tour]` | Créer une branche de conversation, sans modifier les fichiers | — |
| `/import [fichier.json \| codex [uuid] \| claude [uuid]]` | Importer un export ASCLII ou les messages Codex et Claude | — |
| `/new [demande]` | Commencer une nouvelle discussion | `/clear` |
| `/recap` | Résumer les derniers échanges et leurs fichiers | — |
| `/redo` | Rétablir un tour annulé et ses éditions structurées | — |
| `/rename nom` | Renommer la session | — |
| `/restore [nom]` | Revenir à un repère sans écraser d’éditions externes | — |
| `/resume [id \| nom \| last]` | Reprendre une discussion ou le dernier tour interrompu | `/continue` |
| `/retry` | Reprendre un tour ou répéter la dernière demande sans pièces jointes | — |
| `/sessions [all \| archived \| recherche]` | Lister, rechercher et rouvrir les discussions | — |
| `/share [ouvrir]` | Créer une copie HTML locale à partager soi-même | — |
| `/timeline [numéro]` | Voir un tour ou créer une branche à partir de celui-ci | — |
| `/unarchive id` | Restaurer une discussion archivée | — |
| `/undo` | Annuler le dernier tour et ses éditions structurées | — |
| `/unshare` | Supprimer la copie HTML locale si elle est intacte | — |

## Sécurité

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/approve` | Réessayer une action refusée après réexamen des arguments | — |
| `/permission [ask \| auto \| full \| read \| status]` | Choisir et enregistrer les autorisations du PC et du mobile | — |

## Terminal

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/animations [demo \| veille \| normal \| calme \| rapide \| reset \| accueil, réflexion, réponse ou outils puis objet]` | Choisir les objets animés et leur vitesse | `/demo` |
| `/config [propriété valeur]` | Consulter ou modifier la configuration utilisateur | — |
| `/keymap [commande c-touche \| reset]` | Afficher ou modifier les raccourcis clavier | — |
| `/pet [lynx \| owl \| bot \| fox \| off]` | Choisir la mascotte ASCII | — |
| `/privacy [on \| off]` | Masquer e-mails, IP et profils Windows à l’écran | — |
| `/raw [on \| off]` | Afficher la réponse Markdown brute | — |
| `/statusline [agent model mode permissions context tokens cwd branch id \| off \| reset]` | Configurer les champs de la ligne d’état | — |
| `/theme [nom \| #RRGGBB [#RRGGBB] \| mix teinte1 teinte2 \| save nom \| delete nom \| list \| reset]` | Prévisualiser les couleurs et composer un duo | `/themes` |
| `/timestamps [on \| off]` | Afficher l’heure des événements | — |
| `/title [texte avec {project} {agent} {model} \| off \| reset]` | Définir le titre de la fenêtre du terminal | — |
| `/tui [rich \| ascii \| plain]` | Changer l’affichage du terminal | — |
| `/veille` | Voir le lys en pleine floraison et ses métamorphoses | — |
| `/vim [on \| off]` | Basculer entre l’édition Vim et Emacs | — |

## Extensions

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/browser [list \| start nom \| attach port \| open URL \| window URL \| tabs \| use id \| snapshot \| action \| stop]` | Piloter des fenêtres et onglets Chromium | — |
| `/hooks [add before\|after commande \| enable \| disable \| remove événement]` | Configurer les commandes shell avant ou après un tour | — |
| `/mcp [add nom cible \| connect nom \| login nom VARIABLE \| tools \| call nom outil {…} \| disconnect nom \| remove nom]` | Gérer des serveurs MCP stdio ou HTTPS | — |
| `/memory [add texte \| remove n \| on \| off \| clear]` | Gérer les notes locales de ce projet | — |
| `/plugins [add source ou demande [--i consignes] \| update nom [--i consignes] \| list \| enable nom \| disable nom]` | Créer ou adapter un plugin avec le modèle actif et gérer les extensions | — |
| `/presets [add nom texte \| run nom [arguments] \| remove nom]` | Créer ou utiliser des commandes personnelles | — |
| `/skills [nom [demande]]` | Découvrir les compétences Markdown et en joindre une au tour | — |

## Médias et données

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/embed [--model nom] texte` | Enregistrer un vecteur au format JSON | — |
| `/image [--model nom] description` | Générer une image dans un nouveau fichier | — |
| `/moderate texte` | Afficher la classification du texte par OpenAI | — |
| `/speak [--model nom] texte` | Créer un fichier audio à partir d’un texte | — |
| `/transcribe [--model nom] chemin` | Transcrire un enregistrement du projet | — |
| `/voice [chemin audio \| chat \| direct \| translate fr fichier.wav]` | Dicter le prochain message ou parler au modèle audio | — |

## Compatibilité

Le registre est testé contre l’inventaire ASCLII. Pour retrouver les anciennes commandes, consulte les [correspondances de la version 1.5](migration-commandes.md).

Les commandes qui dépendent d’un service externe ont une portée propre à ASCLII. Le [guide d’utilisation](../README.md) précise ces différences.
