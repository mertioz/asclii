# ASCLII Mobile

Le téléphone commande une instance dédiée du CLI installée sur le PC. Les deux utilisent les mêmes réglages et la même base de conversations. L’application affiche les messages enregistrés et les sorties des commandes lancées sur le téléphone. Elle ne recopie pas l’écran, le brouillon ou les invites d’une autre fenêtre de terminal.

## Utilisation

- Ouvre ASCLII. L’en-tête indique le nom de l’ordinateur et la liaison active. Le bouton de réglage propose les modes automatique, Wi-Fi uniquement et relais uniquement.
- Touche le menu de gauche pour reprendre une discussion du PC. Les 30 derniers échanges apparaissent en premier. Remonte pour charger les messages précédents. Les modifications enregistrées dans la discussion ouverte sont relevées environ toutes les huit secondes quand l’app est au premier plan et au repos.
- Le bouton **+** ouvre une nouvelle discussion. Touche le dossier pour changer de projet, le profil pour changer d’agent, ou le nom du modèle en bas pour choisir dans le catalogue de ta clé. Pour changer de fournisseur, passe par les réglages ou saisis `/provider`.
- Le bouton **/** affiche les commandes et leurs alias. Tu peux aussi les saisir directement. Pour reprendre un ancien fil dont le modèle n’est plus disponible, utilise `/models` avant la prochaine demande.
- Les confirmations, les listes et les champs secrets s’ouvrent sur le téléphone. Une confirmation expire après trois minutes. Une déconnexion ne vaut jamais accord. Le téléphone charge le lys et les autres motifs depuis les mêmes données que le CLI. Touche l’animation de `/veille` pour la fermer.
- Les chemins, commandes shell, fichiers joints, périphériques audio, exports et presse-papiers de `/copy` correspondent au PC. L’app permet également de sélectionner du texte Android. Le rendu mobile privilégie le texte et les tableaux simples. Les raccourcis clavier et les animations de démonstration sont adaptés au tactile.
- La fermeture de l’écran coupe la liaison. Le PC continue les étapes autorisées. À la reconnexion, l’app rejoint le tour actif ou recharge son résultat. Si un outil attend ton accord, la nouvelle connexion reçoit une nouvelle demande. Au bout de trois minutes, l’étape est suspendue et peut être reprise avec `/continue`.

Dans **Options → Clés API**, choisis **Voir les priorités** pour afficher les listes des trois fournisseurs. **Exporter en ZIP chiffré** enregistre leur contenu sur le PC et propose une copie dans **Téléchargements/ASCLII** sur le téléphone. La copie mobile ne contient que l’archive protégée. Voir le [format JSON et l’exemple d’import](../docs/export-cles.md).

### Autorisations et réglages communs

Ouvre **Options → Autorisations** ou tape `/permission`. Le mode affiché dans l’en-tête est conservé sur le PC et le téléphone. `auto` laisse l’agent créer et modifier les fichiers mais demande ton accord pour les commandes shell, déplacements et suppressions. `full` supprime les confirmations pour les outils et les commandes, même après redémarrage. Pour revenir au mode initial, choisis `ask`.

Au premier plan, le téléphone relit les préférences du PC environ toutes les huit secondes. Il applique le modèle, l’effort et les réglages de raisonnement au prochain tour disponible. Une conversation en attente garde ses paramètres en cours. Si une demande arrive après un changement de conversation ou d’autorisations sur le PC, le téléphone affiche un avertissement et remet le texte dans le champ de saisie si celui-ci est vide. Vérifie le fil avant de renvoyer la demande. Un changement de fournisseur ouvre un fil indépendant. L’ancien reste disponible dans le menu des conversations.

### Mode continu

Dans **Options → Continu · 24 h**, active le mode sur le modèle choisi. Pour une seule demande, tape `/continu` suivi de ta consigne. Touche la ligne de progression pendant le travail pour consulter l’état, suspendre ou annuler la tâche. Après une pause, touche le niveau d’effort pour reprendre ou renouveler l’échéance. Le PC doit rester éveillé et connecté. Chaque vérification du modèle peut consommer des tokens supplémentaires. Avec GPT-6.3 Astra, le menu propose **Persistent · Astra**.

### Effort et clés de secours

Touche le niveau près du profil ou saisis `/variant` pour voir les efforts du modèle. Dans **Options → Clés API**, ajoute des clés en saisie masquée, teste leur catalogue ou déplace une clé à la position voulue. Les secrets sont conservés sur le PC. Les compteurs par clé restent accessibles avec `/usage keys`. Les règles de bascule et de récupération figurent dans le [guide du CLI](../README.md#priorité-des-clés-api).

## Accès et sécurité

Le service utilisateur `asclii-mobile.service` fonctionne dans la session graphique Linux. Il utilise le compte courant et démarre les conversations dans le dossier personnel, avec les permissions habituelles du CLI. Le téléphone associé peut contrôler les outils et autoriser des commandes avec les droits de ce compte. Protège son déverrouillage. En cas de perte, exécute **`asclii mobile off`** sur le PC. Avant tout nouvel appairage, révoque le certificat du téléphone en retirant `phone.der` du répertoire d’identité, puis remplace ses jetons de relais et mets à jour leurs empreintes côté Worker.

Le téléphone annonce un service local temporaire par DNS-SD. Le PC utilise Avahi et ouvre une connexion sortante sur le réseau IPv4 privé. Si la découverte locale échoue, les deux appareils peuvent se connecter à un Worker Cloudflare via WebSocket sécurisé. Le relais utilise un seul Durable Object avec hibernation et transmet les enregistrements TLS binaires sans conserver la conversation. Les adresses de connexion, les horaires et le volume de trafic restent visibles pour l’hébergeur. La liaison TLS interne exige les certificats des deux appareils. La clé privée du téléphone est créée dans Android Keystore. Celle du PC reste sur le PC. L’APK ne contient ni clé de fournisseur ni secret d’appairage.

Le mode Wi-Fi direct fonctionne sans relais pendant la session. Le mode à distance nécessite Internet sur le PC et le téléphone. La consommation [Workers](https://developers.cloudflare.com/workers/platform/pricing/) et [Durable Objects](https://developers.cloudflare.com/durable-objects/platform/pricing/) dépend du plan et des autres usages du compte. Les appels aux modèles dépendent toujours du compte IA. Aucun tunnel public entrant sur le PC n’est requis.

## Première installation depuis les sources

Le paquet cible Android 17 et demande Android 11 ou plus récent. La compilation utilise le JDK d’Android Studio, la plateforme Android 37.0, les Build Tools 37.0.0, ADB, Python 3.12+, OpenSSL, Avahi, systemd utilisateur, curl et unzip. Les trois dépendances Java sont récupérées sur Maven Central et vérifiées par SHA-256. Les licences sont intégrées dans l’APK.

1. Depuis la racine du dépôt, installe la version Linux avec `sh install-linux.sh` puis lance `bash mobile/identity.sh`. Le script conserve les clés et jetons sous `~/.local/share/asclii/mobile/` ou l’équivalent XDG. Garde une sauvegarde privée du certificat de signature, de sa clé et de son mot de passe pour les futures installations Android.
2. Déploie `mobile/relay/worker.mjs` en tant que module Worker dédié. Utilise un Durable Object SQLite de classe `Link` lié sous le nom `LINK`, avec une migration initiale `new_sqlite_classes = ["Link"]`. Renseigne les variables `PHONE_HASH` et `DESKTOP_HASH` avec les empreintes des fichiers `phone.token` et `desktop.token` affichées par le script. Garde les jetons originaux privés. Active le sous-domaine workers.dev du Worker. Une installation utilise son propre Worker.
3. Enregistre le nom d’hôte du Worker dans `relay.host` à côté des jetons, sans protocole ni chemin. Ne place aucun de ces fichiers dans Git.
4. Vérifie que le téléphone désiré est le seul appareil autorisé dans `adb devices`. Lance `bash mobile/sync.sh`. Cette commande reconstruit l’APK, l’installe avec l’autorisation réseau local, associe le téléphone via ADB, installe la copie PC et redémarre la liaison. Elle n’associe pas automatiquement un deuxième appareil. Pour un transfert initial interrompu, vérifie l’appareil puis lance `python3 mobile/pair.py --retry`.
5. Ouvre ASCLII sur Android. L’installation suivante peut utiliser le même script. Les sources et le répertoire de compilation `.asclii/mobile/` peuvent rester sur un disque externe. Une fois les deux copies installées, ni le disque ni ADB ne sont requis pour la connexion.

## Mises à jour et tests

Les mises à jour automatiques de la version Linux suivent les publications stables GitHub. Redémarre la liaison après une mise à jour du service avec `systemctl --user restart asclii-mobile.service`. Android nécessite une installation signée. Le script `bash mobile/sync.sh` applique les changements locaux aux deux appareils. Utilise-le hors d’une génération en cours.

Le relais remplace une liaison restée ouverte après une coupure dès que le même appareil se reconnecte avec son jeton. L’ancienne liaison ne peut plus transmettre de données à la nouvelle. Le PC et le téléphone établissent une nouvelle session TLS. Lance `node --test mobile/relay/worker.test.mjs` pour simuler ces coupures hors ligne.

Les tests Python de `tests/test_mobile.py` utilisent une paire de sockets locale et des fournisseurs simulés. Ils vérifient la reprise, les commandes, la pagination, les révisions concurrentes, les refus d’action et le flux de réponse. Pour vérifier le trajet réel, compare `/status` depuis le Wi-Fi direct et le mode relais uniquement, puis repasse en automatique.
