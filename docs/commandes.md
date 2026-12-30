# Commandes ASCLII

Le terminal propose **118 commandes** et **140 alias**. Tape / pour filtrer, puis Tab pour compléter. La commande /help nom affiche la syntaxe détaillée.

Les crochets signalent les arguments facultatifs. Les commandes personnelles s’ajoutent à cette liste.

## Système

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/doctor [online]` | Vérifier l’installation ou tester l’accès au catalogue | `/about` `/version` `/debug-config` |
| `/exit` | Quitter et conserver la session | `/quit` `/q` `/bye` |
| `/feedback [commentaire]` | Créer un ZIP de diagnostic local, sans conversation ni clé | — |
| `/help [nom \| recherche]` | Voir les commandes et chercher par mot-clé | `/?` `/commands` `/h` |
| `/reload` | Relire la configuration, les agents, commandes et compétences | — |
| `/update [status \| check \| now \| on \| off]` | Vérifier ou installer la dernière version stable depuis GitHub | `/upgrade` `/maj` |
| `/warnings [clear]` | Voir les derniers avertissements de ce terminal | `/errors` |

## Fournisseurs

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/budget [nombre \| tokens N \| usd montant \| off]` | Régler les pauses par appels, tokens et coût estimé de cette session | `/max-steps` |
| `/connect [openai \| deepseek \| vercel] [session \| status \| --stdin]` | Connecter OpenAI, DeepSeek ou Vercel AI Gateway en saisie masquée | `/login` `/auth` `/key` |
| `/daybreak [blue \| off \| status]` | Choisir le programme OpenAI autorisé pour le projet | — |
| `/eco [on \| off \| status]` | Réduire le contexte et l’effort automatique sans changer de modèle | `/economy` |
| `/effort [auto \| none \| minimal \| low \| medium \| high \| xhigh \| max \| persistent]` | Régler l’effort du modèle | `/reasoning` `/variant` `/variants` `/think` |
| `/fast [on \| off]` | Activer le niveau de service Fast facturé par OpenAI | — |
| `/logout [openai \| deepseek \| vercel]` | Oublier la clé du fournisseur choisi | `/disconnect` |
| `/model [identifiant [effort] \| list \| all \| info \| refresh \| search texte]` | Choisir un modèle ou parcourir le catalogue de la clé | `/models` |
| `/persistent [on \| off \| status]` | Activer le raisonnement Persistent natif d’Astra | `/persist` |
| `/profile [openai \| deepseek \| vercel]` | Voir le fournisseur et la connexion | `/me` `/whoami` `/account` |
| `/provider [openai \| deepseek \| vercel]` | Choisir OpenAI, DeepSeek ou Vercel AI Gateway | `/providers` |
| `/remote [on \| off]` | Exécuter les tours Responses en arrière-plan chez OpenAI | — |
| `/status` | Afficher le contexte et les réglages de la session | `/info` |
| `/teams [org-id [proj_id] \| reset]` | Choisir les en-têtes organisation et projet OpenAI | `/team` `/org` `/orgs` `/project` |
| `/thinking [on \| off \| effort]` | Régler la réflexion DeepSeek ou les synthèses de raisonnement OpenAI | `/toggle-thinking` |
| `/usage [last \| all \| project \| key [identifiant] \| keys]` | Voir le coût indicatif, les tokens et les lectures et écritures du cache | `/cost` `/stats` `/tokens` `/limits` |
| `/window [soonest \| 2h \| 8h]` | Choisir une fenêtre différée OpenAI pour les tâches compatibles | `/delai` |

## Agents

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/agent [profil] [tâche]` | Activer un agent et lui confier une tâche | `/mode` |
| `/agents [profil \| sessions]` | Choisir un profil ou lister les sessions d’agents | `/modes` |
| `/ask [question]` | Poser une question sans modifier le projet | `/chat` `/explain` |
| `/background [2h \| 8h] demande` | Envoyer une tâche OpenAI et détacher le suivi | `/detach` |
| `/code [objectif]` | Développer et vérifier les changements | `/build` `/act` |
| `/debug [problème]` | Reproduire et corriger un problème | `/fix` |
| `/docs [objectif]` | Activer la rédaction de documentation | — |
| `/explore [question]` | Explorer les fichiers et les dépendances en lecture seule | — |
| `/goal [objectif \| status \| pause \| resume \| done \| clear]` | Démarrer un objectif suivi et le conserver entre les tours | `/objective` |
| `/orchestrator [objectif]` | Coordonner le travail et proposer des délégations | — |
| `/parallel agent1,agent2 tâche` | Lancer jusqu’à cinq analyses indépendantes en parallèle | `/swarm` |
| `/plan [objectif]` | Planifier en lecture seule | `/architect` |
| `/quick question` | Poser une question isolée sans outils, historique ni consignes de projet | `/direct` |
| `/review [uncommitted \| staged \| branch base \| commit \| PR] [consignes]` | Relire un diff Git, une branche, un commit ou une PR | — |
| `/side [question]` | Poser une question dans une branche de lecture isolée | `/btw` |
| `/spawn profil tâche` | Lancer un agent de lecture dans une nouvelle discussion | `/delegate` |
| `/subagents [id]` | Retrouver et ouvrir les agents lancés depuis ce fil | `/children` |
| `/test [objectif]` | Confier la validation à l’agent de tests | `/tests` |
| `/todos` | Retrouver le dernier plan présenté par l’agent | `/todo` `/tasks` `/progress` |
| `/web [on \| off \| demande]` | Activer la recherche web ou lancer une recherche ponctuelle | `/search-web` |

## Projet

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/bg commande` | Lancer une commande shell en arrière-plan | — |
| `/cd chemin` | Ouvrir un autre dossier ou y déplacer la discussion | `/move` |
| `/context [demande à simuler]` | Estimer localement le prochain contexte et voir sa répartition | `/attachments` `/estimate` |
| `/daemon [start \| stop \| status]` | Contrôler les processus d’arrière-plan de cette instance | — |
| `/diff [turn \| head \| staged \| branch base]` | Afficher les changements Git ou les éditions du dernier tour | `/changes` |
| `/drop [chemin \| all]` | Retirer une ou toutes les pièces jointes | `/detach-file` |
| `/editor [ébauche]` | Composer un message dans l’éditeur externe | `/edit` |
| `/files [motif]` | Parcourir les fichiers du projet | `/ls` `/tree` |
| `/git [status \| log \| diff]` | Voir l’état Git ou les derniers commits | — |
| `/ide [chemin]` | Joindre un fichier ou la sélection de l’éditeur externe | — |
| `/init` | Créer un fichier AGENTS.md adapté au projet | — |
| `/mention [chemin]` | Joindre un fichier au prochain message | `/add` `/attach` `/file` |
| `/ps [pid]` | Voir les processus lancés par ASCLII et leur sortie | `/jobs` `/terminals` |
| `/pwd` | Afficher le dossier actif | `/cwd` |
| `/read chemin` | Afficher un fichier texte numéroté | `/cat` |
| `/search texte` | Chercher du texte dans le projet | `/grep` `/find` |
| `/shell commande` | Exécuter une commande shell explicite | `/run` `/terminal` |
| `/stop [pid \| all]` | Arrêter les terminaux lancés ici | `/kill` |
| `/worktree [list \| add nom \| open chemin]` | Lister, ouvrir ou créer un worktree Git | — |

## Sessions

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/app` | Ouvrir une vue HTML locale, en lecture seule | — |
| `/archive` | Archiver la discussion active | — |
| `/cancel` | Annuler une tâche en attente, y compris chez OpenAI | `/abort` |
| `/checkpoint [nom \| list \| remove nom]` | Poser un repère avant une série d’éditions | `/checkpoints` |
| `/compact [local \| ai]` | Réduire le contexte actif en conservant la transcription | `/summarize` `/compress` |
| `/copy [code \| numéro \| session]` | Copier la dernière réponse ou un bloc de code | `/copy-session` |
| `/delete` | Supprimer la conversation locale après confirmation | `/forget-session` |
| `/export [fichier.md \| fichier.json]` | Exporter les messages en Markdown ou JSON | `/save` |
| `/fork [numéro du tour]` | Créer une branche de conversation, sans modifier les fichiers | `/branch` |
| `/import [fichier.json \| codex [uuid] \| claude [uuid]]` | Importer un export ASCLII ou les messages Codex et Claude | `/resume-codex` `/resume-claude` |
| `/new [demande]` | Commencer une nouvelle discussion | `/clear` `/reset` |
| `/recap` | Résumer les derniers échanges et leurs fichiers | `/summary` |
| `/redo` | Rétablir un tour annulé et ses éditions structurées | — |
| `/rename nom` | Renommer la session | — |
| `/restore [nom]` | Revenir à un repère sans écraser d’éditions externes | — |
| `/resume [id \| nom \| last]` | Reprendre une discussion ou le dernier tour interrompu | `/continue` `/load` |
| `/retry` | Reprendre un tour ou répéter la dernière demande sans pièces jointes | `/again` |
| `/sessions [all \| archived \| recherche]` | Lister, rechercher et rouvrir les discussions | `/history` `/list` `/chats` |
| `/share [ouvrir]` | Créer une copie HTML locale à partager soi-même | — |
| `/timeline [numéro]` | Voir un tour ou créer une branche à partir de celui-ci | `/messages` |
| `/unarchive id` | Restaurer une discussion archivée | — |
| `/undo` | Annuler le dernier tour et ses éditions structurées | `/rewind` |
| `/unshare` | Supprimer la copie HTML locale si elle est intacte | — |

## Sécurité

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/approve` | Réessayer une action refusée après réexamen des arguments | — |
| `/auto-approve [on \| off]` | Activer ou couper les approbations automatiques du terminal | `/autoapprove` `/approve-all` `/approveall` |
| `/permissions [ask \| read \| auto \| full]` | Régler les autorisations du terminal actuel | `/approvals` `/permission` |
| `/sandbox [on \| off]` | Restreindre les outils de l’agent à la lecture structurée | — |
| `/setup-default-sandbox [on \| off]` | Démarrer les prochains terminaux en lecture seule | — |

## Terminal

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/animations [demo \| veille \| normal \| calme \| rapide \| reset \| accueil, réflexion, réponse ou outils puis objet]` | Choisir les objets animés et leur vitesse | `/animation` `/motion` `/objets` `/demo` |
| `/caffeinate [on \| off]` | Garder Windows éveillé pendant un tour | `/caffenate` `/awake` |
| `/config [propriété valeur]` | Consulter ou modifier la configuration utilisateur | `/settings` `/prefs` |
| `/experimental` | Voir les options activables et leurs effets | `/features` |
| `/keymap [commande c-touche \| reset]` | Afficher ou modifier les raccourcis clavier | `/keys` `/shortcuts` |
| `/pet [lynx \| owl \| bot \| fox \| off]` | Choisir la mascotte ASCII | `/pets` |
| `/privacy [on \| off]` | Masquer e-mails, IP et profils Windows à l’écran | — |
| `/raw [on \| off]` | Afficher la réponse Markdown brute | — |
| `/statusline [agent model mode permissions tokens cwd branch id \| off \| reset]` | Configurer les champs de la ligne d’état | — |
| `/theme [nom \| #RRGGBB [#RRGGBB] \| mix teinte1 teinte2 \| save nom \| delete nom \| list \| reset]` | Prévisualiser les couleurs et composer un duo | `/themes` `/color` `/colors` |
| `/timestamps [on \| off]` | Afficher l’heure des événements | `/toggle-timestamps` |
| `/title [texte avec {project} {agent} {model} \| off \| reset]` | Définir le titre de la fenêtre du terminal | — |
| `/tui [rich \| ascii \| plain]` | Changer l’affichage du terminal | — |
| `/veille` | Voir le lys en pleine floraison et ses métamorphoses | `/idle` `/screensaver` |
| `/vim [on \| off]` | Basculer entre l’édition Vim et Emacs | — |

## Extensions

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/hooks [add before\|after commande \| enable \| disable \| remove événement]` | Configurer les commandes shell avant ou après un tour | — |
| `/mcp [add nom cible \| connect nom \| login nom VARIABLE \| tools \| call nom outil {…} \| disconnect nom \| remove nom]` | Gérer des serveurs MCP stdio ou HTTPS | `/mcps` `/apps` `/connectors` |
| `/memories [add texte \| remove n \| on \| off \| clear]` | Gérer les notes locales de ce projet | `/memory` `/remember` |
| `/plugins [enable nom \| disable nom]` | Gérer les extensions Markdown locales | `/plugin` |
| `/presets [add nom texte \| run nom [arguments] \| remove nom]` | Créer ou utiliser des commandes personnelles | `/preset` `/prompts` `/workflow` `/workflows` |
| `/skills [nom [demande]]` | Découvrir les compétences Markdown et en joindre une au tour | `/skill` |

## Médias et données

| Commande | Fonction | Alias |
| --- | --- | --- |
| `/embed [--model nom] texte` | Enregistrer un vecteur au format JSON | `/embeddings` |
| `/image [--model nom] description` | Générer une image dans un nouveau fichier | `/imagine` |
| `/moderate texte` | Afficher la classification du texte par OpenAI | `/moderation` |
| `/speak [--model nom] texte` | Créer un fichier audio à partir d’un texte | `/tts` |
| `/transcribe [--model nom] chemin` | Transcrire un enregistrement du projet | `/stt` |
| `/voice [chemin audio \| chat \| direct \| translate fr fichier.wav]` | Dicter le prochain message ou parler au modèle audio | `/dictate` |

## Compatibilité

Les noms s’appuient sur les références [Codex CLI](https://learn.chatgpt.com/docs/developer-commands#built-in-slash-commands) et [Kilo CLI](https://kilo.ai/docs/code-with-ai/platforms/cli). Le test d’inventaire compare les commandes et les alias au relevé du 15 décembre 2026.

Les commandes qui dépendent d’un service externe ont une portée propre à ASCLII. Le [guide d’utilisation](../README.md) précise ces différences.
