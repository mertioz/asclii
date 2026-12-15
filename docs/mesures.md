# ASCLII 1.2.0 · Mesures du contexte

Le profil équilibré est le réglage de départ. Sur les huit fichiers source du test, le volume estimé des requêtes baisse de **22,2 %**. Sur un historique long et des journaux très répétitifs, la réduction atteint **71,5 %** avec le profil équilibré et **80,3 %** avec le profil Éco. Ce sont des volumes d’entrée comparatifs. Les économies de facturation et la qualité des réponses d’un modèle réel n’ont pas été mesurées.

## Comparaison hors ligne

Les nombres représentent les tokens obtenus avec le même encodage local sur les corps JSON, cumulés sur **tous** les envois du scénario. Le dernier scénario mesure aussi l’arrêt d’un agent bloqué.

| Scénario | Appels avant → après | 1.1.0 | Équilibré | Éco |
| --- | ---: | ---: | ---: | ---: |
| Salutation seule | 1 → 1 | 1 324 | 75 | 81 |
| Première demande de code | 1 → 1 | 1 330 | 1 207 | 1 229 |
| Huit fichiers source différents | 12 → 12 | 82 903 | 64 536 | 64 800 |
| Question après 75 échanges | 1 → 1 | 24 731 | 7 471 | 4 170 |
| Lectures répétées et longs journaux | 13 → 13 | 200 216 | 57 889 | 58 175 |
| 75 échanges et les mêmes outils | 13 → 13 | 504 416 | 143 974 | 99 345 |
| Recherche vide répétée en boucle | 50 → 3 | 128 825 | 3 765 | 3 831 |

La réduction en mode Éco vient surtout de l’historique plus court. Quand les entrées sont déjà petites, les réglages supplémentaires peuvent ajouter quelques tokens. Le bénéfice éventuel d’un effort de raisonnement réduit sur la sortie n’est pas inclus.

## Vérifications

- Dans la version 1.1.0, l’ancienne consigne CSV disparaissait de la requête après 75 échanges. Les deux nouveaux profils conservent cet extrait et le dernier bilan.
- Les scénarios avec outils contiennent encore le nom du coefficient, les informations sur le fichier et le diagnostic d’échec. La synthèse des journaux conserve la référence au résultat consultable pendant le tour.
- Sur la série combinée, la requête la plus volumineuse passe de 51 689 à 13 036 tokens de comparaison, ou 9 603 en mode Éco.
- Le contrôle sur le code utilise exactement les mêmes huit fichiers ASCLII 1.1.0 dans chaque essai, sans lecture de fichier répétée ni journal synthétique.
- La recherche volontairement bloquée est mise en pause avant le quatrième appel. La reprise reste possible. Les scénarios qui progressent conservent le même nombre de requêtes.

## Méthode et limites

Le banc d’essai `packaging/benchmark.py` utilise le vrai moteur local, un dossier temporaire, un transport HTTP simulé et des séquences d’outils prédéfinies. Les données de conversation sont synthétiques. Le chemin temporaire est normalisé. Les nombres sont calculés par `tiktoken 0.14.0` avec `o200k_base` sur le JSON visible, y compris les schémas et les paramètres. Aucun appel de génération n’a été envoyé à OpenAI.

Les [compteurs du fournisseur](https://developers.openai.com/api/docs/guides/token-counting) peuvent différer, notamment pour le formatage, les images, le raisonnement, les outils et les états de reprise. Le coût dépend du modèle et du [cache](https://developers.openai.com/api/docs/guides/prompt-caching). Les statistiques de `/usage` s’appuient sur les relevés reçus et le [barème OpenAI](https://developers.openai.com/api/docs/pricing) consulté le 15 décembre 2026. Pour connaître les frais réels, consulte la [consommation du projet](https://platform.openai.com/usage).

Les seuils en dollars et en tokens arrêtent les envois **entre deux requêtes**. Un appel déjà accepté peut dépasser le seuil.
