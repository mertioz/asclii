# Passage de la version 1.4 à la version 1.5

Le registre et les traitements des 118 commandes et 140 alias ont été examinés. La nouvelle version expose 111 commandes et 11 alias. Huit entrées du menu ont été regroupées et une nouvelle commande, `/keys`, gère les priorités des clés API. Le nom `/keys`, ancien alias de `/keymap`, ouvre désormais les clés API. Pour les raccourcis clavier, utilise `/keymap`. Les anciens noms supprimés cessent de fonctionner. Adapte les préréglages et les scripts qui les appellent.

## Critères retenus

- Les synonymes qui exécutaient la même fonction avec les mêmes arguments ont été retirés. Les raccourcis `/q`, `/models`, `/themes`, `/cost` et `/variant` restent disponibles. Les alias ne créent pas de deuxième entrée dans le menu.
- Les commandes partageant une fonction ont été comparées selon leur effet. Par exemple, `/move` conserve le fil en changeant de dossier, `/cd` en crée un nouveau. `/continue` relance un tour en attente, `/resume` permet de le consulter. `/retry` permet aussi de réémettre une demande terminée après confirmation.
- Les raccourcis des agents sélectionnent des instructions et des droits distincts. `/ide` sans argument peut joindre une sélection externe. `/bg` et `/shell` ont des cycles de vie distincts. `/compact` modifie le contexte alors que `/recap` l’affiche. Ces actions sont conservées.
- Les réglages de permissions passent par `/permissions`. Pour retrouver la demande de confirmation, choisis `ask`. Le niveau `full` nécessite toujours une confirmation. La préférence des prochains lancements s’écrit `/permissions default read` ou `/permissions default ask`.
- `/thinking off` sur DeepSeek devient `/effort none`, et `/thinking on` devient `/effort auto`. La synthèse OpenAI reste accessible par `/config reasoning_summary on` ou `off`. Le raccourci `/mode persistent` devient `/persistent on`.
- `/status` regroupe l’état des options auparavant consultables avec `/experimental`. Les commandes dédiées restent utilisables. Le maintien en éveil sous Windows se règle par `/config caffeinate on` ou `off`.

## Correspondances des anciens noms

Les commandes sans changement de nom ni suppression d’alias sont décrites dans le [catalogue des commandes](commandes.md).

| Anciens noms retirés | Commande de remplacement |
| --- | --- |
| `/mode` `/agents` `/modes` | `/agent` |
| `/animation` `/motion` `/objets` | `/animations` |
| `/app` | `/share ouvrir` |
| `/chat` `/explain` | `/ask` |
| `/auto-approve` `/autoapprove` `/approve-all` `/approveall` | `/permissions full` ou `/permissions ask` |
| `/detach` | `/background` |
| `/max-steps` | `/budget` |
| `/caffeinate` `/caffenate` `/awake` | `/config caffeinate` |
| `/abort` | `/cancel` |
| `/checkpoints` | `/checkpoint` |
| `/build` `/act` | `/code` |
| `/summarize` `/compress` | `/compact` |
| `/settings` `/prefs` | `/config` |
| `/login` `/auth` `/key` | `/connect` |
| `/attachments` `/estimate` | `/context` |
| `/copy-session` | `/copy session` |
| `/fix` | `/debug` |
| `/forget-session` | `/delete` |
| `/changes` | `/diff` |
| `/about` `/version` | `/doctor` |
| `/detach-file` | `/drop` |
| `/economy` | `/eco` |
| `/edit` | `/editor` |
| `/reasoning` `/variants` `/think` `/thinking` | `/effort` |
| `/embeddings` | `/embed` |
| `/quit` `/bye` | `/exit` |
| `/experimental` `/features` `/info` | `/status` |
| `/save` | `/export` |
| `/ls` `/tree` | `/files` |
| `/branch` | `/fork` |
| `/objective` | `/goal` |
| `/?` `/commands` `/h` | `/help` |
| `/imagine` | `/image` |
| `/resume-codex` | `/import codex` |
| `/resume-claude` | `/import claude` |
| `/shortcuts` | `/keymap` |
| `/disconnect` | `/logout` |
| `/mcps` `/apps` `/connectors` | `/mcp` |
| `/memories` | `/memory` |
| `/remember` | `/memory add` |
| `/add` `/attach` `/file` | `/mention` |
| `/moderation` | `/moderate` |
| `/reset` | `/new` |
| `/swarm` | `/parallel` |
| `/approvals` `/permission` | `/permissions` |
| `/persist` | `/persistent` |
| `/pets` | `/pet` |
| `/architect` | `/plan` |
| `/plugin` | `/plugins` |
| `/preset` `/prompts` `/workflow` `/workflows` | `/presets` |
| `/me` `/whoami` `/account` | `/profile` |
| `/providers` | `/provider` |
| `/jobs` `/terminals` | `/ps` |
| `/cwd` | `/pwd` |
| `/direct` | `/quick` |
| `/cat` | `/read` |
| `/summary` | `/recap` |
| `/load` | `/resume` |
| `/again` | `/retry` |
| `/sandbox` | `/permissions read` ou `/permissions ask` |
| `/grep` `/find` | `/search` |
| `/history` `/list` `/chats` | `/sessions` |
| `/setup-default-sandbox` | `/permissions default read` ou `/permissions default ask` |
| `/run` `/terminal` | `/shell` |
| `/btw` | `/side` |
| `/skill` | `/skills` |
| `/delegate` | `/spawn` |
| `/tts` | `/speak` |
| `/kill` | `/stop` |
| `/children` | `/subagents` |
| `/team` `/org` `/orgs` | `/teams` |
| `/tests` | `/test` |
| `/color` `/colors` | `/theme` |
| `/toggle-thinking` | `/effort none` ou `/effort auto` |
| `/messages` | `/timeline` |
| `/toggle-timestamps` | `/timestamps` |
| `/todo` `/tasks` `/progress` | `/todos` |
| `/stt` | `/transcribe` |
| `/rewind` | `/undo` |
| `/upgrade` `/maj` | `/update` |
| `/stats` `/tokens` `/limits` | `/usage` |
| `/idle` `/screensaver` | `/veille` |
| `/dictate` | `/voice` |
| `/errors` | `/warnings` |
| `/search-web` | `/web` |
| `/delai` | `/window` |
