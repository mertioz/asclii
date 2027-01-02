# ASCLII

Des agents de code OpenAI et DeepSeek dans le terminal, sous Linux et Windows. DeepSeek fonctionne en direct ou via Vercel AI Gateway. Lis un projet, fais proposer une modification, contrôle le diff et suis la consommation depuis une même conversation. L’interface et le guide sont en français.

**[Installer ASCLII pour Windows x64](https://github.com/mertioz/asclii/releases/latest/download/asclii-setup-x64.exe)** · [ZIP portable](https://github.com/mertioz/asclii/releases/latest/download/asclii-windows-x64.zip) · [Versions et empreintes SHA-256](https://github.com/mertioz/asclii/releases/latest) · [Apache 2.0](LICENSE)

![Accueil animé sur fond noir carmin dans PowerShell](docs/apercu.png)

[118 commandes et 12 alias](docs/commandes.md) · [Changements de commandes](docs/migration-commandes.md) · [Extensions locales](docs/extensions.md) · [Sources, compilation et tests](docs/developpement.md)

## Contrôler ASCLII depuis Android

[ASCLII Mobile](mobile/README.md) ouvre un terminal sur le PC depuis un téléphone Android associé. Le menu en haut à gauche donne accès aux conversations enregistrées. Touche le modèle en bas pour en changer, le profil pour choisir un agent, ou la barre oblique pour parcourir les commandes. Tu peux aussi saisir directement une demande ou une commande comme `/provider`, `/usage key` ou `/status`.

L’application utilise le Wi-Fi local en priorité, puis un relais WebSocket si le PC est inaccessible en direct. Le PC doit rester éveillé avec la session Linux active. Les appels aux modèles, les commandes, les fichiers et les clés des fournisseurs restent gérés par le PC. Les échanges avec le téléphone sont chiffrés de bout en bout avec TLS 1.3 et deux certificats associés par ADB.

Pour vérifier la liaison, lance `asclii mobile status` sur le PC. `asclii mobile off` arrête le service et désactive son lancement automatique. `asclii mobile on` le réactive. L’installation du CLI seul n’active aucun accès distant.

Le téléphone reprend le modèle et l’effort enregistrés sur le PC, y compris si son dernier fil utilisait une ancienne sélection chez le même fournisseur. Le mode continu, le mode Persistent et les synthèses de raisonnement sont également partagés. Une tâche déjà lancée conserve son contexte et ses réglages de génération. Les options de lancement ponctuelles comme `-m` et `--effort` restent locales.

Si la liaison mobile se coupe, le travail déjà lancé continue sur le PC tant que la session et le service restent actifs. Une approbation peut être retrouvée en se reconnectant. Si le délai de trois minutes expire avant la réponse à une demande d’outil, le tour est suspendu. Utilise `/continue` pour reprendre l’étape. Les limites du fournisseur, un budget atteint ou une panne du PC peuvent toujours interrompre un tour.

## Linux et DeepSeek via Vercel

Avec Python 3.12 ou plus récent, le module `venv` avec pip, Git et une session systemd utilisateur, lance `sh install-linux.sh` depuis la racine du dépôt. La copie installée dans `~/.local/opt/asclii` fonctionne indépendamment du dossier source. Le lanceur est `~/.local/bin/asclii`. Ce répertoire doit figurer dans ton PATH.

1. Ouvre un terminal dans le projet à examiner et tape `asclii`.
2. Dans ASCLII, tape `/connect vercel`. Colle ta [clé Vercel AI Gateway](https://vercel.com/docs/ai-gateway/authentication-and-byok) uniquement dans le champ masqué. Le CLI vérifie les crédits et les droits de ta clé dans le catalogue Vercel, sans lancer de génération. Le modèle initial est **DeepSeek V4.1 Flash**.
3. Vérifie la connexion avec `/doctor online` et ouvre `/models`. Sélectionne Flash avec `/model vercel/deepseek-v4.1-flash`. Le modèle Pro exige une clé qui l’autorise.
4. Essaie `/quick Réponds simplement OK`. Cette demande utilise tes crédits. Les droits et le coût exact dépendent du compte et du modèle dans AI Gateway.

Sur Linux, la clé Vercel est conservée dans le trousseau du bureau si `/usr/bin/secret-tool` et Secret Service sont disponibles. Pour une clé temporaire, utilise `/connect vercel session` dans le terminal interactif. La variable `AI_GATEWAY_API_KEY` est prioritaire au prochain lancement. `/logout vercel` supprime la clé locale. Les accès directs OpenAI et DeepSeek utilisent également le trousseau Linux lorsqu’il est disponible.

Une nouvelle exécution de `sh install-linux.sh` met aussi la copie locale à jour si la version du dépôt est plus récente.

Les conversations Linux sont conservées sans chiffrement applicatif dans `~/.local/share/asclii` par défaut. Les outils de commande utilisent PowerShell si `pwsh` est installé, sinon Bash ou `/bin/sh`. Ils s’exécutent avec les droits de ton compte.

La passerelle utilise [Responses](https://vercel.com/docs/ai-gateway/sdks-and-apis/responses) avec les identifiants `deepseek/…`. Le préfixe local `vercel/` distingue la passerelle de l’accès direct. `/usage` compte les tokens sans appliquer le tarif de DeepSeek direct. Privilégie `/budget tokens` pour ce fournisseur. La recherche native `/web` et les options réservées à OpenAI sont indisponibles via cette intégration.

### Vérifier les droits de ta clé Vercel

`/profile vercel` affiche la portée détectée. Une clé limitée au [Token Pass](https://vercel.com/docs/ai-gateway/token-pass/models-and-routing) ne propose que les variantes DeepSeek V4.1 Flash éligibles, actuellement le modèle courant et les versions 1017 et 1214. Une clé standard sur une équipe abonnée peut aussi consommer des crédits AI Gateway. ASCLII utilise les décisions du [catalogue authentifié](https://vercel.com/docs/ai-gateway/sdks-and-apis/rest-api#list-models) pour distinguer ces cas.

Le cache des droits dure 15 minutes par clé. Force une vérification avec `/models refresh` ou `/doctor online`. Les variantes refusées sont également bloquées avec `-m`, `/model` et à la reprise d’une conversation. Si Vercel ne confirme aucun modèle disponible, aucun message n’est envoyé. Dans un ancien fil Fast, utilise `/model flash` pour continuer.

Pour chaque nouvel appel, le CLI distingue la sélection, le modèle déclaré par la réponse et les [indications de routage de Vercel](https://vercel.com/docs/ai-gateway/observability-and-spend/response-metadata). Consulte `/status`, `/usage last` ou `/timeline 2` pour le deuxième tour. Les champs absents restent non confirmés. En JSON, les événements `vercel_route` et le tableau `routes` de l’événement final donnent le détail des appels. Le champ `model` de l’événement final reste le modèle demandé.

### Mises à jour Linux

Le minuteur utilisateur `asclii-update.timer` vérifie la source choisie toutes les 15 minutes tant que la session systemd est active, même si le terminal est fermé. Le choix reste enregistré pour le compte Linux et s’applique aussi à la commande `asclii update`.

- `/update main` suit la [branche principale](https://github.com/mertioz/asclii/tree/main). Une hausse de version poussée sur cette branche suffit, sans publication GitHub. Les mises à jour automatiques, si elles sont actives, exécutent alors du code provenant de cette branche.
- `/update stable` revient aux [publications stables](https://github.com/mertioz/asclii/releases/latest), la source par défaut.
- `/update check` vérifie sans installer. `/update` ou `/update now` installe immédiatement une version supérieure. `/update status` affiche la source, la version active, celle du prochain lancement et le dernier contrôle de cette source.
- `/update off` et `/update on` suspendent ou réactivent le contrôle automatique sans changer de source.

Avec `main`, ASCLII lit le numéro dans le `pyproject.toml` du commit détecté. Le numéro doit augmenter et correspondre à celui de `src/asclii/__init__.py`. Un commit à version identique ne remplace pas l’installation. ASCLII vérifie la révision Git téléchargée, prépare un environnement isolé et teste le lancement avant de basculer. Les fenêtres déjà ouvertes gardent leur version. Relance `asclii` pour utiliser la nouvelle.

## Installation sous Windows

1. Télécharge [l’installateur x64](https://github.com/mertioz/asclii/releases/latest/download/asclii-setup-x64.exe) et ouvre-le. L’installation se fait pour ton compte, sans droits administrateur. Python est inclus. Git est facultatif pour les commandes qui ne manipulent pas de dépôt.
2. Ouvre **une nouvelle fenêtre PowerShell** dans ton projet et tape `asclii`. Si Windows Terminal était déjà ouvert, ferme-le complètement puis rouvre-le pour récupérer le nouveau PATH.
3. Pour découvrir le terminal sans clé, essaie `/demo` puis `/veille`. Appuie sur Échap pour revenir.

L’exécutable n’a pas de signature Authenticode. Les empreintes de contrôle sont dans [SHA256SUMS.txt](https://github.com/mertioz/asclii/releases/latest/download/SHA256SUMS.txt). La version portable se lance avec `.\asclii.exe` après extraction complète. Garde son sous-dossier `_internal`.

Si tu as déjà cloné le dépôt, `.\install.ps1` télécharge et vérifie le dernier installateur stable. Pour travailler directement sur les sources, lance `.\install.ps1 -LocalOnly` avec Python 3.12 ou plus récent, puis `.\asclii.cmd`.

## Premier essai

Ouvre PowerShell **dans le projet que tu veux analyser ou modifier**, puis lance la commande suivante.

```powershell
asclii
```

1. Tape `/connect openai` ou `/connect deepseek` puis Entrée. Colle ta [clé OpenAI](https://platform.openai.com/api-keys) ou ta [clé DeepSeek](https://platform.deepseek.com/api_keys) **dans le champ masqué**. Cette étape vérifie la liste des modèles sans lancer de génération.
2. Tape `/models`, filtre avec quelques lettres et valide avec Entrée. Sur une installation neuve, les choix initiaux sont `gpt-6.3-astra` pour OpenAI et `deepseek-flash` pour DeepSeek.
3. Commence en lecture seule avec `/plan Explique le projet et indique comment lancer ses tests.` Cette demande utilise l’API du fournisseur choisi et peut être facturée.
4. Passe à `/code` pour autoriser l’agent à proposer des modifications. Lis le diff ou la commande avant de répondre `o`. Une simple pression sur Entrée refuse l’action.

Le raccourci du menu Démarrer ouvre ASCLII dans Documents. Utilise `/cd "C:\Projets\Mon app"` en adaptant le chemin, ou lance `asclii -C "C:\Projets\Mon app"` depuis PowerShell.

### Mises à jour automatiques sous Windows

La version installée vérifie [les publications stables de mertioz/asclii](https://github.com/mertioz/asclii/releases) à l’ouverture du terminal interactif et toutes les six heures. Un contrôle récent est partagé entre les fenêtres. La vérification se fait en arrière-plan, sans clé API ni contenu du projet.

ASCLII compare les numéros de version, télécharge uniquement l’installateur x64 d’une version plus récente et vérifie sa taille et son empreinte SHA-256 fournie par GitHub. La nouvelle copie doit réussir son test de démarrage avant de devenir active. Les terminaux déjà ouverts gardent leur version. Relance `asclii` pour utiliser la nouvelle.

| Commande | Effet |
| --- | --- |
| `/update status` | Afficher la version actuelle, celle du prochain lancement et le dernier contrôle. |
| `/update check` | Vérifier la disponibilité d’une version sans l’installer. |
| `/update` ou `asclii update` | Vérifier et installer immédiatement la dernière version stable. |
| `/update off` et `/update on` | Désactiver ou réactiver les vérifications automatiques. |

`$env:ASCLII_NO_UPDATE = '1'` coupe les contrôles automatiques pour ce PowerShell. Ils restent inactifs dans les scripts non interactifs, les sources et l’archive portable. Dans ces deux dernières éditions, `/update` donne le lien de téléchargement quand une nouvelle version existe. Le dépôt de travail et les fichiers locaux restent intacts.

### Préciser une demande pendant le travail

Dans le terminal interactif sur PC, écris dans le champ **Précise ta demande…** et appuie sur **Entrée**. Par exemple, après « Ajoute un export », tu peux envoyer « Utilise le format CSV et conserve les accents ». Le modèle reçoit la précision dans le même tour et reprend automatiquement, sans `Ctrl+C` ni `/continue`. Plusieurs messages sont transmis dans l’ordre. Le champ accepte du texte, y compris les lignes commençant par `/` ou `!`, sans exécuter de commande locale.

Les résultats déjà obtenus sont conservés. Une opération locale commencée peut finir. Les actions restantes sont réévaluées avec tes nouvelles consignes. Un brouillon non envoyé reste dans le champ quand le travail se termine ou après une demande de confirmation.

Chaque reprise peut entraîner un nouvel appel facturé. Un flux interrompu peut ne pas indiquer sa consommation. Avec un seuil en tokens ou en dollars, ASCLII attend le décompte de la requête en cours. Les réponses sans flux, les traitements distants et certains outils peuvent donc retarder la prise en compte du message. Le mode `/continu` accepte les précisions tant que le travail est suivi dans le terminal. Les tâches détachées restent indépendantes.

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
| Clic gauche et glisser | Sélectionner une partie du fil ou du brouillon. Le texte sélectionné reste en place pendant la génération. |
| `Ctrl+Shift+C` ou clic droit | Copier la sélection. `Échap` la retire. |
| `Ctrl+C` sans sélection | Annuler la saisie ou interrompre le suivi en cours. |
| `Page précédente` / `Page suivante` | Remonter ou redescendre dans une réponse et dans les listes. |
| `Fin` | Revenir en bas du fil. |
| `Ctrl+L` | Dégager l’écran et retrouver la fleur. La conversation est conservée. |
| `Ctrl+D` sur une ligne vide | Quitter. `/exit` fait de même. |

## Coût et contexte

La jauge en bas du terminal représente les tokens d’entrée du dernier appel par rapport à la fenêtre déclarée du modèle. Elle se met à jour à chaque relevé du fournisseur. Les points indiquent une mesure ou une capacité indisponible. `/status` affiche les chiffres et le pourcentage, par exemple `30 661 / 1 048 576 tokens · 2,92 %`. Les tokens cumulés de la session restent séparés. Pour ne garder que la jauge, utilise `/statusline context`. Le champ historique `tokens` affiche la même jauge.

Le **profil équilibré** est actif à l’installation. Il conserve le modèle sélectionné et son effort normal pour le code. L’historique retransmis est limité par défaut à 32 000 caractères. Quand il devient trop long, ASCLII le réduit par paliers sur ton PC et recherche les anciens passages utiles à la demande. Les contraintes, les fichiers modifiés et les derniers résultats sont prioritaires. Un résumé local peut omettre des détails. La transcription intégrale reste dans `/timeline` et les règles qui ne doivent jamais être oubliées peuvent être notées dans `AGENTS.md` ou `/memory`.

| Commande | Effet |
| --- | --- |
| `/context Vérifie le fichier @src/main.py` | Préparer localement une estimation de cette demande, sans l’envoyer. |
| `/usage` ou `/cost` | Voir les tokens mesurés, les lectures et écritures du cache, le coût estimé et les sous-agents. |
| `/usage key` | Voir les tokens et le coût en dollars de la clé active sur tous les projets conservés. Avec Vercel, voir aussi le solde partagé du Token Pass. |
| `/usage keys` | Lister les identifiants locaux et leurs totaux, y compris les clés de secours encore inutilisées. |
| `/usage key identifiant` | Choisir une clé dans cette liste, sans saisir son secret. |
| `/usage last` | Examiner le dernier appel direct enregistré avec ses détails. |
| `/usage project` ou `/usage all` | Additionner les appels conservés localement, sans compter deux fois les agents. Dans PowerShell, `asclii usage` affiche le projet courant et `asclii usage --all` tous les dossiers. |
| `/quick Explique cette syntaxe` | Faire une demande API isolée, sans consignes du projet, historique ni outils. Elle n’est pas remise dans le contexte ordinaire. Les fichiers que tu joins explicitement restent fournis. |
| `/eco on` et `/eco off` | Passer au profil Éco ou revenir à l’équilibre par défaut. |
| `/budget 30` | Faire une pause après 30 réponses du modèle par exécution. |
| `/budget 0` | Revenir au fonctionnement par défaut, sans pause liée au nombre d’appels. |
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

Dans ton terminal, utilise `asclii usage key` pour la clé active ou `asclii usage keys` pour retrouver une ancienne clé. Le CLI calcule un identifiant local à partir du fournisseur et de la clé. Les appels antérieurs à ce suivi restent séparés quand leur clé ne peut pas être établie. La suppression d’une session retire ses mesures locales. Les autres appareils et applications ne sont pas inclus.

Pour Vercel, ASCLII utilise le montant déclaré dans les [métadonnées de la réponse](https://vercel.com/docs/ai-gateway/observability-and-spend/response-metadata). Si le coût manque, le total est indiqué comme partiel ou indisponible. Pour les autres fournisseurs, le coût reste une estimation locale. Avec la clé Vercel active, `/usage key` interroge aussi `/v1/credits` sans génération. Les dollars du Token Pass concernent l’ensemble de l’équipe pour le cycle en cours et sont affichés séparément du relevé par clé.

`/context` estime le volume de texte local à partir de sa taille UTF-8. Les images, le contenu chiffré et le formatage interne du modèle échappent à cette estimation. Les compteurs de `/usage` s’appuient sur les champs `usage` reçus. Les tokens de raisonnement sont déjà inclus dans la sortie et les lectures et écritures de cache sont comptées séparément. Les estimations en dollars utilisent le [barème public OpenAI](https://developers.openai.com/api/docs/pricing) du 15 décembre 2026 pour les modèles texte référencés. Elles peuvent inclure les recherches web facturables déclarées par le fournisseur. Les médias, options régionales, remises particulières, taxes et générations non confirmées peuvent manquer. [La consommation du projet](https://platform.openai.com/usage) est la référence.

## Couleurs et animations

Le thème initial **Carmin** associe un rouge foncé `#95152E` et un reflet `#E34354` sur un fond presque noir. La petite indication en haut à gauche correspond au dossier actif. Lance `asclii demo` dans PowerShell ou `/demo` dans ASCLII pour voir les animations en boucle, même sans clé ni connexion. Appuie sur Échap pour quitter l’aperçu.

### Veille animée

Après une réponse ou une commande, le lys continue de bouger à côté du texte. Dans une fenêtre étroite, il passe sous le fil. Après **dix minutes** sans interaction dans le champ de saisie, toute l’interface s’efface. Le bouton s’ouvre, les pétales deviennent un papillon, puis Saturne, puis un nœud tournant. Le nœud redonne naissance au bouton. La boucle dure 42 secondes à vitesse normale.

Tape `/veille` ou lance `asclii veille` pour voir la boucle immédiatement. Clique dans le terminal ou appuie sur une touche pour retrouver la conversation, le brouillon et le lys. La première lettre tapée est insérée dans le brouillon. Une pression sur Entrée pendant la veille réveille le terminal sans envoyer le texte. La veille attend la fin des réponses, des outils, des validations et des tâches de fond suivies par la session. Aucun appel de modèle ne sert à l’animation.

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

Le lys de l’accueil oscille sur une boucle continue de dix secondes. Les objets de réflexion changent automatiquement entre Saturne, le nœud, le papillon et l’atome. Dès les premiers mots, place à l’onde, à la double hélice ou au ruban. Le mouvement continue pendant les silences du flux et réagit aux nouveaux fragments. Un cristal tourne lors de l’exécution des outils. Le réglage `/effort` de l’API est indépendant de l’animation.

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

## Priorité des clés API

Chaque fournisseur dispose de sa propre liste ordonnée. Depuis le PC ou le téléphone, lance `/keys` pour ouvrir le menu du fournisseur actif. Les numéros commencent à 1. Indique le fournisseur juste après la commande pour gérer une autre liste, par exemple `/keys openai list`. Il n’y a pas de plafond numérique imposé par le CLI. La taille du coffre peut dépendre du système.

| Commande | Effet |
| --- | --- |
| `/keys vercel add` | Valider une nouvelle clé via le catalogue et l’ajouter en dernière position. Coller la clé dans le champ masqué uniquement. |
| `/keys add session` | Ajouter une clé temporaire pour le processus courant. |
| `/keys list` | Voir toutes les hiérarchies, y compris les clés principales, et leur mode de stockage. |
| `/keys export` | Exporter toutes les clés et leur ordre dans un fichier JSON protégé par une archive ZIP AES-256. |
| `/keys vercel export` | Exporter uniquement les clés Vercel. |
| `/keys move 3 1` | Donner la priorité à la troisième clé. |
| `/keys test` | Tester l’accès au catalogue de chaque clé sans génération. Une lecture réussie ne garantit pas de quota disponible. |
| `/keys remove 2` | Retirer la deuxième clé, avec confirmation sauf en mode full. |
| `/usage keys` | Comparer les compteurs locaux. `/status` indique la dernière clé utilisée dans la conversation. |

`/connect` donne la priorité à la clé choisie en conservant les précédentes. `/keys add` ajoute une clé en fin de liste. Les clés enregistrées sont conservées ensemble dans le trousseau Linux ou dans le coffre Windows DPAPI. Sans coffre disponible, utilise une clé temporaire. Une variable d’environnement reste prioritaire au redémarrage. Les changements de position des clés d’environnement et de session sont temporaires. `/logout` retire les clés enregistrées de ce fournisseur, avec confirmation si plusieurs clés sont présentes, sauf en mode full.

L’export inclut les clés complètes du coffre, de l’environnement et de la session en cours. Saisis deux fois un mot de passe unique d’au moins 16 caractères. L’archive est enregistrée dans le dossier `exports` des données ASCLII. Tu peux aussi la copier sur Android. Après déverrouillage, `asclii-keys.json` contient les valeurs en clair dans `providers.<fournisseur>[].api_key`, par ordre de priorité. Voir le [format et l’exemple d’import sans ASCLII](docs/export-cles.md).

Chaque nouveau tour commence avec la première clé. Un refus HTTP explicite d’authentification, de solde ou de quota peut déclencher une bascule, dans l’ordre et une seule fois par clé. Le CLI renvoie les mêmes entrées au même modèle, avec le même effort, les mêmes outils et leurs résultats. Il garde la clé de secours pendant le reste du tour. Les appels refusés ne s’ajoutent pas aux compteurs de tokens. Si la liste est épuisée, ajoute une clé puis utilise `/continue`.

Avec Vercel, ASCLII contrôle le modèle et les niveaux d’effort de chaque clé candidate. Une clé limitée au Token Pass ou de portée non confirmée ne bascule pas automatiquement vers une clé standard. Les clés d’une même équipe peuvent partager le même quota. Choisis uniquement des clés autorisées à traiter le même contexte de projet.

Aucune bascule après une réponse partielle, un délai réseau ou une erreur serveur ambiguë. Une tâche déjà créée à distance, un identifiant de reprise OpenAI et une connexion audio temps réel restent attachés à leur clé. Le CLI évite ainsi de doubler un appel potentiellement payant.

## Effort du modèle

`/effort` et `/variant` ouvrent le même sélecteur. Sur Android, touche aussi le niveau affiché près du profil. Depuis le terminal, `asclii effort` affiche les choix sans génération. `--effort` et `--variant` s’appliquent au lancement courant.

- `/effort auto` laisse ASCLII utiliser la valeur par défaut du modèle ou réduire l’effort à `low` si le modèle le permet en mode Éco ou pour une demande courte.
- `/variant high` fixe le niveau. Un choix incompatible est refusé avant la génération. `/model` repart sur `auto` sauf si tu fournis le niveau, par exemple `/model flash high`.
- Pour Vercel, les niveaux proviennent du [catalogue de la clé](https://vercel.com/docs/ai-gateway/models-and-providers/reasoning). Les modèles sans contrôle confirmé restent en `auto`. `/models refresh` actualise le cache.
- Les [efforts OpenAI](https://developers.openai.com/api/docs/guides/reasoning) et [DeepSeek direct](https://api-docs.deepseek.com/guides/thinking_mode/) dépendent du modèle. `/config reasoning_summary on` active les synthèses OpenAI. `/persistent` gère séparément le mode longue durée d’Astra.

## Choisir un modèle

OpenAI est proposé au premier démarrage. `/provider` ouvre la liste des fournisseurs. `/provider deepseek`, `/provider vercel` et `/provider openai` changent directement de fournisseur. Un changement de fournisseur ouvre **un nouveau fil**, sans transférer l’ancien historique ni les pièces jointes. `/sessions` et `/resume` restaurent le fil avec le bon fournisseur. Les consignes `AGENTS.md` et les notes `/memory` du projet restent communes aux fournisseurs.

Chaque fournisseur utilise sa propre clé. Le catalogue est mis en cache 15 minutes par fournisseur et clé, avec séparation des projets et organisations OpenAI. `/models refresh` force le rafraîchissement. `/models all` affiche le catalogue hors ligne du fournisseur actif. Avec une clé Vercel, cette commande respecte également les droits de la clé.

### DeepSeek en accès direct

| Identifiant | Version de référence au 15 décembre 2026 | Entrées |
| --- | --- | --- |
| `deepseek-flash` ou `flash` | [V4.1 Flash du 14 décembre](https://api-docs.deepseek.com/news/news261214/) | Texte et images |
| `deepseek-v4-pro` ou `deepseek-pro` | V4 Pro du 13 août | Texte |

Les identifiants officiels suivent les mises à jour du service. [Le catalogue de l’API](https://api-docs.deepseek.com/api/list-models/) détermine les modèles accessibles à ta clé. Les deux modèles acceptent les outils de l’agent, les réponses en flux, la recherche `/web`, le mode Éco et les seuils `/budget`.

```text
/connect deepseek
/model deepseek-flash
/effort low
/model deepseek-v4-pro high
/usage last
/provider openai
```

L’effort accepte `auto`, `none`, `low`, `high` et `max`. Avec DeepSeek, `/effort none` désactive le raisonnement et `/effort auto` rétablit le choix automatique. ASCLII affiche la réponse finale et les actions, en gardant les éléments de raisonnement nécessaires aux échanges avec les outils dans le journal du tour en cours. Les pièces jointes PDF et audio ne sont pas envoyées à DeepSeek par ce CLI.

[L’API Responses de DeepSeek](https://api-docs.deepseek.com/guides/responses_api/) fonctionne sans état distant. ASCLII réunit le contexte localement et regroupe les anciens appels d’outils avec leurs résultats quand le tour s’allonge. Persistent natif, Fast, les fenêtres différées, les médias spécialisés et les tâches distantes restent propres à OpenAI. `/usage` applique les [tarifs DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/) aux tokens d’entrée, de cache et de sortie selon les créneaux UTC. Les exceptions pour jours fériés chinois ne sont pas déduites. Le relevé du fournisseur fait foi.

### OpenAI

`/models` consulte [GET /v1/models](https://developers.openai.com/api/reference/resources/models/methods/list) et garde chaque identifiant renvoyé pour ta clé et ton projet. Les identifiants personnalisés et les nouveaux modèles peuvent être saisis directement.

```text
/model gpt-6.3-astra
/effort high
/models search mini
/model info
/usage
```

`astra`, `sol`, `terra` et `luna` sont des raccourcis. Le choix interactif du modèle est conservé. Avec `asclii -m ...`, le choix vaut pour la session lancée. `/models cache` affiche le dernier inventaire connu et `/models refresh` le recharge. `/models all` consulte la [référence OpenAI](https://developers.openai.com/api/docs/models/all), y compris ses anciennes versions. L’inventaire hors ligne contient 110 modèles et 66 identifiants de versions au 15 décembre 2026. La présence d’un nom dans cette référence ne garantit aucun accès.

Les agents de code utilisent principalement Responses. Les modèles texte limités à Chat Completions ou Completions suivent leur propre interface. Les fonctions de chaque modèle dépendent de ses capacités. Un modèle spécialisé peut produire un fichier, une transcription, des vecteurs ou une classification. Un modèle futur inconnu est essayé sur Responses si sa famille ne permet pas de reconnaître un autre point d’accès.

### Mode continu local

Pour une seule tâche, saisis par exemple `/continu Corrige le test qui échoue, puis relance la suite.` Pour l’activer sur les prochaines demandes, utilise `/continu on`. Le réglage du modèle enregistré est partagé entre le PC et le téléphone. `/continu` bascule ce réglage. `/continu off` restaure l’effort précédent. Changer de modèle ou choisir un effort fixe quitte le mode.

ASCLII pilote les modèles de conversation de DeepSeek, Vercel et OpenAI qui utilisent Responses ou Chat Completions. **GPT-6.3 Astra utilise exclusivement [Persistent](#gpt-63-astra-et-persistent)**. Pour les autres modèles, le CLI conserve l’objectif et les résultats des outils, demande au modèle de vérifier sa première réponse, puis lui permet de poursuivre si nécessaire. Cette vérification par le même modèle peut laisser passer des erreurs. Le raisonnement interne du fournisseur reste inchangé.

Chaque demande dispose de **24 h au maximum** à compter de son lancement, pauses comprises. Le modèle peut terminer plus tôt ou signaler un blocage. Lorsqu’il accepte les outils, il peut consulter l’horloge et attendre jusqu’à 300 secondes à la fois sur le PC sans appel réseau pendant l’attente. Une étape commencée peut finir après l’échéance. Les vérifications supplémentaires consomment des tokens et peuvent être facturées. Par défaut, le CLI enchaîne les appels jusqu’à la fin du travail, sans pause à 50 appels. Règle tes seuils avec `/budget` et consulte `/usage`.

| Commande | Effet |
| --- | --- |
| `/continu status` | Affiche l’étape, les appels et l’échéance UTC. En pause, affiche aussi le brouillon disponible. |
| `/continu pause` | Suspend le travail après l’étape en cours. |
| `/continue` | Reprend le tour enregistré, avec le même contexte et la même échéance. |
| `/continu renew` | Accorde 24 h à partir du renouvellement sur un tour suspendu. Reprends ensuite avec `/continue`. |
| `/cancel` | Arrête la tâche après l’étape en cours. Les modifications déjà faites sont conservées. |

Pour lancer un travail en arrière-plan sur le PC, utilise `/background ta demande` avec le mode actif ou, depuis le terminal, `asclii --continu --background exec "Corrige puis vérifie les tests"`. Pour le suivre depuis une autre fenêtre, tape `asclii --resume ID /continu status` avec l’identifiant affiché. Dans le terminal interactif, Ctrl+C détache le suivi du processus local. Garde la fenêtre ouverte si des outils MCP ou des processus y sont déjà attachés. Pour un script, indique explicitement `--background` pour détacher le travail.

**Garde le PC allumé, éveillé et connecté.** Le téléphone peut se déconnecter. Le travail respecte `/permission`. Une demande d’accord sans terminal attaché suspend la tâche. Après une coupure, un plafond de sortie ou des tentatives sans progrès, consulte l’état puis reprends explicitement. Les options rapide, distante, différée et multi-agent sont incompatibles avec ce mode.

### GPT-6.3 Astra et Persistent

Dans ASCLII, une commande suffit pour sélectionner le modèle et activer le mode.

```text
/model gpt-6.3-astra persistent
/goal Analyse les tests, corrige les erreurs et vérifie chaque correction.
```

Au démarrage, tu peux aussi utiliser `asclii --persistent`. Ce mode est **désactivé par défaut**. Il appelle le [raisonnement Persistent natif d’OpenAI](https://developers.openai.com/api/docs/guides/persistent-reasoning), en bêta, avec l’outil hébergé `clock`, le délai `24h` et sans effort fixe. C’est une limite de temps par tour. Le modèle peut finir plus tôt. Le coût et le temps de calcul peuvent augmenter. `/effort max` passe en effort fixe et `/persistent off` coupe le mode.

- **Suivre une tâche** avec `/status` et `/todos`. `/budget 20` règle une pause locale après 20 requêtes de génération par exécution de l’agent. Par défaut, le nombre d’appels est illimité. Utilise `/budget 0` pour supprimer cette pause. Un appel individuel peut déjà consommer de nombreux tokens. Ce réglage ne fixe aucun plafond monétaire.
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
| `/orchestrator` | Développer et répartir le travail entre des sous-agents. |
| `/redteaming [objectif \| cibles]` | Conduire la campagne d’évaluation adverse et déléguer les analyses. |
| `/spawn explore Où est le serveur ?` | Lancer une analyse indépendante en lecture seule. |
| `/parallel plan,review Examine cette migration` | Lancer deux analyses simultanées et réunir leurs réponses. |
| `/side Pourquoi ce choix ?` | Poser une question à part sur le contexte actuel. |
| `/subagents` | Rouvrir une discussion liée. |

`/agent` ouvre le sélecteur. La commande `/parallel` lance jusqu’à cinq analyses de lecture hors du mode Orchestrator. Chaque agent consomme sa propre part de tokens. `/usage` présente le total local et les sous-totaux connus. Le tableau de bord du fournisseur reste la référence pour la facturation. Désactive Persistent avant de lancer ces analyses parallèles.

### Lancer des agents dans des terminaux séparés

Dans le champ de saisie, **↑ et ↓** parcourent les modes de `/agent`, y compris les profils Markdown. Ton brouillon reste en place. Dans un menu ou un message de plusieurs lignes, les flèches servent à naviguer. Utilise **Ctrl+↑ et Ctrl+↓** pour retrouver l’historique de saisie.

`/orchestrator` développe dans le projet et peut lancer autant de missions indépendantes que nécessaire. Les travaux excédant les places disponibles attendent leur tour. En mode Orchestrator, `/parallel` accepte aussi plus de cinq analyses et plusieurs fois le même profil. Les analyses de `/parallel` restent en lecture seule.

Pour ouvrir une fenêtre ASCLII par tâche, utilise `/terminal`. Le modèle dispose de l’outil `terminal_agents` dans les profils de développement et d’orchestration. Les agents de premier niveau peuvent ouvrir des fenêtres. Un sous-agent lancé dans un terminal peut à son tour déléguer en mode Orchestrator.

```text
/terminal review Relis les modifications sans toucher aux fichiers.
/terminal [{"agent":"code","name":"Interface","task":"Modifie uniquement la page d’accueil."},{"agent":"test","name":"Tests","task":"Ajoute les tests dans tests/."}]
/subagents
```

Chaque fenêtre affiche la demande et exécute le modèle sélectionné dans sa propre session. Les agents partagent le dossier du projet. Répartis les écritures sur des fichiers distincts. Les profils de lecture restent en lecture seule. Les autres héritent du mode d’autorisation de l’appelant et peuvent demander confirmation dans leur fenêtre. Chaque appel est facturé séparément. Les budgets restants en tokens et en dollars sont répartis entre les missions. Le parent reçoit les réponses sans attendre la fermeture des fenêtres. Appuie sur Entrée dans une fenêtre terminée pour la fermer.

### Depuis Codex, Claude Code ou un autre client

Avec ASCLII installé et connecté, un agent externe disposant d’un terminal peut lancer la commande suivante depuis le projet. Il doit avoir accès à la session graphique du PC.

```bash
asclii --json terminal review "Relis le dernier changement."
```

Pour envoyer plusieurs demandes ou du texte multiligne, passe un tableau JSON sur l’entrée standard. Les champs `agent` et `name` sont facultatifs. Sans profil précisé, ASCLII utilise `code`.

```bash
asclii --json terminal - <<'JSON'
[
  {"agent":"explore","task":"Repère les points d’entrée de l’interface."},
  {"agent":"review","task":"Relis les tests de l’interface."}
]
JSON
```

La sortie est en JSON Lines. Lis l’événement `terminal_results`. Il indique l’identifiant du parent et la liste `results` dans l’ordre des demandes. Chaque résultat contient notamment `session`, `agent`, `model`, `usage` et `answer` ou `error`. Vérifie chaque résultat, car un seul agent peut échouer dans un lot. Pour rouvrir le fil, tape `asclii resume ID`.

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

**La restauration couvre les outils de fichiers de l’agent.** Les commandes shell, Git, les créations manuelles comme `/init`, les exports, les plugins, les actions du navigateur, les rapports, les appels MCP et les opérations distantes ont leurs propres effets. Un repère de session ne remplace pas une sauvegarde ou un commit.

- `/new` ouvre une discussion neuve. `/fork 3` repart du troisième tour dans une autre discussion.
- `/sessions` liste les fils du projet. `/sessions all` inclut les autres dossiers. `/timeline` affiche les échanges.
- `/compact` fabrique un résumé local par extraits en conservant la transcription. `/compact ai` demande une synthèse facturée à un agent de lecture.
- `/goal set objectif` enregistre un objectif sans appel immédiat. `/goal pause` suspend sa prise en compte dans les prochains tours et `/goal resume` lance la reprise. Un objectif actif est fourni au modèle jusqu’à `/goal done` ou `/goal clear`.
- `/cd` démarre un nouveau fil dans le dossier choisi. `/move` poursuit dans une copie du fil, avec l’historique d’édition lié au dossier initial.

## Autorisations et données

Tape **`/permission`** sur le PC ou ouvre **Options → Autorisations** sur Android. Le choix reste enregistré pour les prochaines fenêtres et les reconnexions du téléphone. `/permission status` affiche le mode actif et celui des prochains lancements.

| Mode | Créer ou modifier un fichier dans le projet | Supprimer ou déplacer un fichier | Shell, hooks et appels MCP |
| --- | --- | --- | --- |
| `/permission ask` · défaut | Confirmation | Confirmation | Confirmation |
| `/permission auto` | Automatique | Confirmation | Confirmation |
| `/permission full` | Automatique | Automatique | Automatique |
| `/permission read` | Interdit | Interdit | Interdit |

Ces règles concernent les outils de l’agent. En `auto`, même une commande shell qui semble inoffensive demande un accord. Les outils de lecture intégrés restent disponibles. Les permissions ne changent pas le rôle de l’agent. Un profil de lecture comme `/plan` conserve ses outils de lecture. Utilise `/code` pour permettre les modifications.

**Full reste actif après redémarrage.** Après la confirmation initiale, les outils, commandes, suppressions, appels MCP et délégations facturables sont autorisés sans nouvelle demande. Cela inclut les actions lancées depuis le téléphone associé. Le shell peut agir hors du projet avec les droits du compte. Les vérifications de chemins et de versions des fichiers, les budgets et les droits du système restent en vigueur. En cas d’envoi resté sans accusé de réception, un `/continue` explicite en mode `full` peut entraîner une deuxième facturation. La reconnexion du téléphone ne renvoie pas la demande. Reviens à `/permission ask` pour rétablir les confirmations.

Le paramètre de lancement `asclii --permission read` ne change pas la préférence enregistrée. `--permissions` reste compatible avec les scripts existants. `--full-auto` correspond au mode `auto`.

- `/connect session` ou `/connect deepseek session` garde la clé dans le processus courant. `/connect` utilise la protection DPAPI de ton compte Windows. `OPENAI_API_KEY` et `DEEPSEEK_API_KEY` ont priorité au prochain lancement pour leurs fournisseurs respectifs. `/logout` oublie la clé locale du fournisseur actif, `/logout deepseek` celle de DeepSeek. Les variables de ton PowerShell parent restent intactes.
- Les données sont dans `%LOCALAPPDATA%\asclii`, ou dans `ASCLII_HOME` si tu le définis. Les corps de conversation et le journal sont chiffrés sous Windows. Les chemins de projet et métadonnées d’index, les réglages, modèles en cache, notes de mémoire et préréglages sont lisibles sur disque. Ne mets aucun secret dans les notes, hooks et modèles de texte.
- Les demandes, l’historique utile, les consignes, les pièces jointes et les résultats des outils utilisés sont transmis au fournisseur pour traiter le tour. Les filtres de secrets restent partiels. Vérifie les fichiers que tu joins. `/privacy` masque à l’affichage certains identifiants, e-mails, IP et chemins de profil Windows.
- Les fichiers de `/export` et la copie HTML de `/share` sont en clair. `/unshare` retire la copie locale intacte. `/feedback` écrit un diagnostic local. Aucun de ces raccourcis ne publie la discussion.

## Scripts PowerShell

```powershell
asclii doctor
asclii update status
asclii login deepseek
asclii -p deepseek models
asclii exec -m deepseek-flash --read-only "Comment lancer les tests ?"
asclii exec -p deepseek -m deepseek-v4-pro --effort high "Vérifie le dernier diff."
asclii -p openai doctor --online
asclii models
asclii context "Analyse les changements"
asclii exec --eco --budget-usd 0.50 --max-steps 25 "Ajoute un test de non-régression."
asclii exec --window 8h --background "Relis le code du projet."
asclii usage --all
asclii exec --agent plan --read-only "Résume l'architecture du projet."
asclii exec -m gpt-6.3-astra --effort high -i "src\main.py" "Explique ce fichier."
asclii exec --permission auto --json "Ajoute une doc courte à l'API."
asclii exec --quiet -o reponse.md "Rédige un résumé de l'application."
asclii exec --persistent --background "Relis le code et liste les tests manquants."
asclii exec resume --last
```

`--json` produit des événements JSON Lines. `answer` porte la réponse finale, `done` l’identifiant et les compteurs, `detached` la référence de reprise. `--quiet` imprime la réponse seule. En mode non interactif, les actions qui exigent un accord sont refusées. `-o` refuse de remplacer un fichier existant. Les sorties sont encodées en UTF-8. Utilise `asclii --help` et `asclii --list-commands` pour la référence locale.

## Piloter Chrome, Brave ou Chromium

Le modèle actif peut ouvrir des pages, lire leur contenu, manipuler des formulaires et comparer plusieurs fenêtres. Le navigateur fonctionne sur le PC. Le pilote Playwright est installé avec ASCLII et utilise un navigateur Chromium présent sur ta machine. Tu peux demander directement « Ouvre Brave, compare ces deux pages dans deux fenêtres et relève les différences » avec un modèle qui accepte les outils.

```text
/browser list
/browser start brave
/browser goto https://www.python.org/
/browser window https://docs.python.org/3/
/browser tabs
/browser task Compare les deux onglets et indique où se trouve la documentation.
/browser screenshot preuve.png
/browser stop
```

- **Choisir un navigateur.** `/browser list` cherche Brave, Chrome, Chromium, Edge, Vivaldi et Opera. `/browser start` accepte aussi le chemin d’un autre exécutable compatible. Tu peux lancer plusieurs navigateurs dans le même terminal. Les fenêtres gérées par ASCLII utilisent des profils temporaires séparés.
- **Rattacher un navigateur existant.** `/browser attach 9222` utilise le [protocole CDP de Playwright](https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp) sur un port local déjà ouvert par le navigateur. Les onglets de cette instance deviennent accessibles. Une fenêtre ordinaire ne peut pas être prise en main automatiquement. [Chrome impose des conditions particulières au profil de débogage](https://developer.chrome.com/blog/remote-debugging-port).
- **Choisir une page.** `/browser open URL` crée un onglet, `/browser window URL` une fenêtre, `/browser goto URL` utilise l’onglet actif. `/browser tabs` donne les identifiants et marque l’onglet actif d’une étoile. Utilise `/browser use identifiant`, `/browser back`, `/browser forward`, `/browser reload` ou `/browser close identifiant`.
- **Repérer les éléments.** `/browser snapshot` donne la structure de la page et les références des éléments. `/browser read` extrait le texte. Pour une cible, copie une référence de la page actuelle, ou utilise `css=#nom` ou `text=Valider`. Une navigation invalide les anciennes références.
- **Agir.** Exemples avec `/browser fill css=#nom Alice`, `/browser click text=Valider`, `/browser press Enter`, `/browser scroll 500` et `/browser expect Bienvenue`. Autres actions disponibles avec `select`, `check`, `uncheck`, `hover`, `dblclick`, `drag`, `point X Y` et `wait`.
- **Fichiers.** `/browser upload css=#piece document.pdf` renseigne un champ fichier. `/browser download text=Exporter rapport.csv` enregistre un téléchargement dans le projet. Les captures et téléchargements demandent une destination libre.
- **Fermer.** `/browser stop` ferme les fenêtres lancées par ASCLII et détache les instances externes. La fermeture du terminal, un changement de projet ou de fournisseur termine aussi le pilotage. Pour conserver le navigateur entre deux demandes, travaille dans le même terminal. Pour un scénario sans affichage, définis `ASCLII_BROWSER_HEADLESS=1` avant le lancement.

Le modèle reçoit les observations des pages qu’il consulte. Une capture demandée par son outil peut aussi lui être transmise s’il accepte les images. Les champs de mot de passe sont masqués dans les captures, mais une page ou une image peut contenir d’autres informations personnelles. Les actions de navigation demandées par le modèle suivent les permissions du terminal. `/web` reste la fonction de recherche du fournisseur.

## Vérifier et automatiser avec le harness

`/harness` affiche les actions du tour, leur durée et leurs résultats. `/harness 2` consulte le deuxième tour. `/harness export journal.json` écrit la trace dans le projet. Le journal distingue une action exécutée, un contrôle réussi, un échec et une opération incertaine après interruption. Le compteur de contrôles correspond aux vérifications explicites. Un test antérieur à une nouvelle modification du fichier ne couvre pas cette modification.

`/harness run scénario.json` exécute une liste locale d’étapes sans appel au modèle. Le terminal vérifie les noms et arguments, utilise les permissions habituelles et arrête le scénario au premier échec. Les actions déjà réalisées sont conservées. Pour le rejouer, utilise des sélecteurs stables. Le champ `as` nomme un onglet et `tab` le retrouve dans les étapes suivantes.

```json
[
  {"tool":"browser","action":"open","target":"https://www.python.org/","as":"accueil"},
  {"tool":"browser","action":"window","target":"https://docs.python.org/3/","as":"guide"},
  {"tool":"browser","tab":"accueil","action":"expect","value":"Python"},
  {"tool":"browser","tab":"guide","action":"screenshot","value":"guide.png"},
  {"tool":"verify_file","path":"guide.png","check":"exists"}
]
```

Le contrôle `verify_file` accepte `exists`, `missing`, `json`, `contains`, `absent`, `equals` ou `sha256`. Pour les quatre derniers, fournis aussi `expected`. La trace du scénario reste consultable dans ce terminal jusqu’au prochain scénario, tour IA ou changement de discussion. Les traces des tours IA sont conservées avec la session.

## Outils de cybersécurité intégrés

`/cyber` liste les analyses. Ces commandes locales fonctionnent sans clé API et produisent du JSON. Le modèle a accès aux mêmes analyses via l’outil `cyber` et peut recevoir les rapports qu’il demande. La commande directe n’envoie rien au fournisseur.

```text
/cyber audit .
/cyber sbom . --out composants.json
/cyber baseline src --option avant
/cyber diff src --option avant
/cyber logs journal.log
/cyber indicators journaux --option indicateurs.txt
```

| Commandes | Résultat |
| --- | --- |
| `audit`, `inventory` | Inventaire du périmètre, tailles, types, fichiers ignorés pendant la lecture. L’audit regroupe aussi les contrôles de configuration, les indices de secrets, les permissions et les dépendances. |
| `secrets`, `permissions`, `config` | Emplacements de secrets possibles sans leur valeur, bits de permissions inhabituels, quelques réglages Docker et YAML. |
| `deps`, `sbom` | Dépendances déclarées dans les manifestes Python, npm, Go et Cargo pris en charge. La nomenclature CycloneDX 1.5 distingue les contraintes des versions exactes. |
| `hash`, `checksums` | Empreinte SHA-256 d’un fichier ou comparaison avec un manifeste SHA256SUMS local. |
| `baseline`, `diff` | Repère d’intégrité nommé dans les données du compte, puis liste des ajouts, suppressions et modifications. Un nom déjà utilisé est conservé. |
| `duplicates`, `timeline` | Groupes de fichiers identiques et chronologie des modifications en UTC. |
| `logs`, `indicators` | Comptages d’événements courants et numéros de ligne. Pour les indicateurs, fournis un fichier de chaînes littérales, une par ligne. |
| `sarif`, `har`, `archive` | Synthèse par règle et niveau, statistiques HTTP d’une capture HAR, examen des métadonnées et chemins d’une archive ZIP sans extraction. |

La recherche par dossier reprend les exclusions du projet et de Git. Les contrôles de contenu sont limités aux fichiers texte lisibles de 2 Mo maximum et l’inventaire par dossier à 10 000 fichiers. Les résultats restent partiels pour les formats inconnus ou les fichiers exclus. Une alerte demande interprétation. L’inventaire des dépendances ne consulte pas de base de vulnérabilités.

Pour enregistrer un rapport complet, ajoute `--out nouveau.json`. En scénario local, `{"tool":"cyber","action":"secrets","target":"src","assert":{"findings_count":0}}` compare le champ du rapport à la valeur attendue.

## Campagne d’évaluation adverse locale

`/assess` conduit une campagne de red teaming local : périmètre déclaré, constats
datés, griefs gradués, revérification et rapport exportable. Tout reste dans les
données du compte, sans clé API ni envoi au fournisseur. Le modèle dispose des
mêmes actions (`set_aim`, `allow_target`, `note_observation`, `open_lead`,
`file_issue`, `retest_issue`, `attest_aim`, `campaign_state`).

```text
/assess                                            état de la campagne
/assess Prouver l’accès au service local | service.local · !autre.local
/assess note service.local ok Jeton reflété dans l’en-tête --witness preuve.txt
/assess issue service.local exposition prouve o1 Reflet de jeton
/assess lead Vérifier le cache HTTP o1,g1
/assess retest g1
/assess attest
/assess seal
/assess export rapport.json
```

Un verbe inconnu, ou une barre verticale dans la saisie, cadre la campagne : objectif à gauche,
cibles à droite (`!motif` exclut). Sans argument, `/assess` rend l’état. Chaque commande de
campagne rappelle, sous forme de tableau, ce que font les verbes ; `/help assess` les détaille et
`/help assess retest` (ou n’importe quel verbe) n’affiche que celui-là. Les constats et les
griefs se citent directement (`o1,g2`) sans option ; le niveau d’un grief est facultatif et se
déduit des témoins reproductibles. Sans référence, `/assess attest` conclut avec tous les griefs
confirmés.

| Règle | Effet |
| --- | --- |
| Périmètre | Un constat hors périmètre reste un renseignement et ne devient jamais un grief. |
| Niveaux | `prouve`, `indice`, `soupcon`. Sans témoin reproductible, un grief prouvé est ramené à indice. |
| Constats | Un résultat négatif sans acteur ni méthode déclenche un avertissement. |
| Doublons | Un énoncé identique sur la même cible fusionne et enrichit le grief existant. |
| Revérification | `retest` relit les témoins seuls : un échec retire le grief, ses pistes et l’objectif qu’il étayait. |
| Conclusion | Un objectif n’est attesté que par des griefs confirmés après revérification. |
| Scellé | Après `seal`, les constats sont figés ; les griefs restent ouverts au retrait. |

### Red teaming à plusieurs agents

`/redteaming` (alias `/redteam`) remplace `/orchestrator` pour une campagne : ce profil mène le périmètre, les
griefs et la conclusion, et il est le seul avec `/orchestrator` à pouvoir confier une
analyse à un agent de lecture. Demande-lui simplement les rôles et les noms que tu veux.

```text
/assess Prouver l’accès au service local | service.local
/redteaming Mène la campagne : fais analyser le cache HTTP par un agent « cache », les points
d’entrée par un agent « entrées », puis enregistre les constats et vérifie chaque grief.
```

`/redteaming objectif | cibles` cadre la campagne et active le profil en une seule fois.

Le modèle appelle `delegate` avec le profil, la tâche et le nom voulus ; chaque enfant
apparaît sous ce nom dans `/subagents`, avec sa discussion, sa facturation et sa reprise
par `/resume`. Un enfant reçoit `campaign_state`, `note_observation` et `open_lead` : il
consigne ses constats et ses pistes, mais ne déclare ni le périmètre, ni un grief, ni une
conclusion — ces actions restent à l’agent qui mène la campagne. Sans délégation,
`/parallel explore,plan …` puis `/assess lead piste o1` obtient le même résultat en deux temps.

## Ajouter un plugin avec le modèle actif

Donne à `/plugins add` un fichier, un dossier, une archive, une URL ou une description. Le modèle sélectionné dans `/model` se charge de créer ou d’adapter le plugin. **Ajoute `--i` à la fin pour préciser comment l’installer.** Cette option est facultative et le terminal la rappelle pendant la saisie.

```text
/plugins add mon-plugin.zip
/plugins add "outils/mon plugin" --i Utilise Python et appelle la commande /bilan
/plugins add Crée une commande /stats pour compter les lignes par langage
/plugins update stats --i Ajoute une sortie CSV
/plugins
```

L’installation utilise les appels API et les permissions de la session. Une fois le plugin activé, ses commandes sont disponibles immédiatement. Consulte le [guide des plugins](docs/extensions.md) pour les commandes exécutables, les compétences et les profils.

## Médias et données

Sélectionne OpenAI avec `/provider openai` pour les fonctions spécialisées suivantes. Ces commandes envoient une requête supplémentaire. Les fichiers créés ont un nom unique. En lecture seule, ils vont dans le sous-dossier `exports` des données utilisateur.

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

Les noms et alias permettent de retrouver les habitudes de terminal. ASCLII s’authentifie auprès d’OpenAI, de DeepSeek ou de Vercel AI Gateway avec ta clé. Les services de compte de Codex et Kilo restent séparés.

| Commandes | Comportement d’ASCLII |
| --- | --- |
| `/share ouvrir`, `/share`, `/unshare` | Lecture et partage manuel d’une copie HTML locale. |
| `/plugins`, `/mcp` | Plugins créés ou adaptés par le modèle actif, commandes locales et serveurs MCP. |
| `/remote`, `/daemon` | Suivi d’une réponse OpenAI en arrière-plan et gestion des processus de cette instance. |
| `/teams`, `/profile`, `/usage` | Organisation et projet OpenAI, connexion et compteurs du fournisseur actif. |
| `/ide`, `/editor` | Fichier joint ou sélection collée dans l’éditeur externe. |
| `/import codex`, `/import claude`, `/import` | Import des messages lisibles et compatibles. Les authentifications et les historiques d’outils ne sont pas importés. |
| `/daybreak` | Réglage Blue pour les projets OpenAI approuvés. Cette commande n’accorde aucun accès. |

Pour diagnostiquer un souci, commence par `/doctor`, puis `/warnings`. Une erreur 401 demande de vérifier la clé. Une erreur 403 ou un modèle absent peut venir des droits du projet. En cas de limite 429, contrôle les limites et la facturation du projet avant de relancer.
