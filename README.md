# Athéna Veille

Application de veille sans n8n : espaces indépendants, comptes individuels, sources RSS/Atom et sites HTML sans RSS, équations booléennes, collecte programmée, articles multi-axes, résumés Ollama, newsletters, Gmail et archives HTML.

Ce dépôt contient la version autonome de l’application, utilisable sans n8n. L’ancienne version fondée sur n8n reste disponible dans [NatlaPathai/logi_veille_HEG](https://github.com/NatlaPathai/logi_veille_HEG).

## Récupérer l’application

```text
git clone https://github.com/NatlaPathai/veille.git
cd veille
```

Le dépôt fournit le code, les migrations et la configuration de déploiement. Chaque installation crée ses propres comptes et paramètres ; aucune base de données, aucun destinataire, aucune newsletter ni aucun secret d’installation n’est inclus.

## Démarrage avec Docker (recommandé)

Prérequis : Docker Desktop démarré, avec les conteneurs Linux. Une connexion Internet est nécessaire pour télécharger les images, le modèle, consulter les sources et envoyer avec Gmail. Les analyses IA restent locales.

Sous Windows, ouvrir PowerShell dans ce dossier :

```powershell
.\configurer.ps1
```

Le script crée un `.env` avec deux secrets aléatoires, sans écraser une configuration existante, puis lance Docker Compose. Si l’exécution des scripts est restreinte, copier `.env.example` vers `.env`, remplacer les deux valeurs `REPLACE_...` par deux secrets aléatoires distincts et lancer :

```text
docker compose up --build -d
```

Ouvrir http://localhost:8000 puis créer le premier compte. Il n’existe aucun mot de passe par défaut. Le premier compte dispose également de l’administration technique Django (`/admin/`).

Facultatif, pour les résumés et mots-clés IA : installer le modèle compact proposé. La collecte et le filtrage restent utilisables sans modèle ; les suggestions de mots-clés peuvent être désactivées dans les paramètres de l’espace.

```text
docker compose exec ollama ollama pull qwen3:1.7b
```

Ce choix est un point de départ pour les essais sur processeur, pas une garantie de vitesse ou de qualité. Un autre modèle téléchargé peut être choisi par espace. La mémoire et les performances nécessaires dépendent du modèle et de la longueur des articles. Aucun GPU n’est obligatoire. Le service Ollama est limité à un modèle chargé et une génération à la fois ; l’application sérialise également ses tâches IA. Une adaptation GPU reste possible ultérieurement.

Les cinq services sont `web`, `worker`, `db`, `redis` et `ollama`. PostgreSQL, Redis et Ollama ne publient pas de port sur l’ordinateur. Le site écoute uniquement sur l’interface locale par défaut.

```text
docker compose ps
docker compose logs --tail=100 web worker
docker compose stop
docker compose start
```

Les données restent dans les volumes Docker après un arrêt. Ne pas supprimer les volumes pour une mise à jour. Une seule instance du service `worker` est prévue : elle supprime les verrous IA abandonnés au démarrage.

## Premier parcours

1. Créer un compte, puis un espace avec son nom et son contexte. Ce contexte guide les résumés.
2. Dans **Axes et filtres**, créer au moins un axe. Une équation vide accepte tous les articles des sources associées.
3. Dans **Sources**, choisir le type RSS/Atom, site sans RSS ou page unique ; ajouter une source, l’associer à ses axes, tester puis enregistrer.
4. Dans **Paramètres**, régler le calendrier, le fuseau, la couleur, le logo et le modèle. Le bouton de diagnostic vérifie les modèles disponibles.
5. Cliquer **Lancer la veille**, dans le bandeau visible sur toutes les pages de l’espace, puis suivre **Traitements**. Un clic lit toutes les sources actives de cet espace et applique leurs équations, même si la collecte automatique est désactivée. Les autres espaces et les sources en pause ne sont pas concernés. Le bouton est désactivé pendant une lecture pour éviter de la lancer plusieurs fois. Une fois terminée, cliquer **Voir les articles**. Les tâches en attente sont aussi reprises chaque minute si Redis était momentanément inaccessible.
6. Sélectionner des articles puis **Préparer une newsletter**. Les résumés arrivent en arrière-plan ; recharger l’éditeur après leur génération, en ayant d’abord enregistré les corrections.
7. Modifier les résumés, les rubriques et l’ordre. L’introduction et les destinataires se sauvegardent automatiquement ; chaque résumé corrigé dispose de son propre bouton d’enregistrement.
8. Vérifier l’aperçu, exporter le HTML ou diffuser avec Gmail. Pour une diffusion externe réalisée à partir du HTML, utiliser ensuite **Marquer comme diffusée**.

Le test Gmail envoie uniquement à l’adresse du compte connecté, sans bloquer les articles. Ajouter cette adresse lors de la création du compte ; l’administrateur peut la corriger dans `/admin/`.

Une source peut appartenir à plusieurs axes. Un article correspondant à plusieurs équations est enregistré une seule fois par espace. Deux espaces peuvent conserver indépendamment le même article. Les articles diffusés deviennent indisponibles pour tous les prochains numéros du même espace, même s’ils sont encore présents dans un ancien brouillon.

Les numéros archivés contiennent une copie figée du HTML et des destinataires. Leur contenu n’est pas recalculé après une modification des articles. Un export seul ne constitue pas une diffusion.

## Équations et calendrier

```text
("intelligence artificielle" OR chatbot OR LLM)
AND (enseignement OR éducation OR pédagog*)
AND NOT (recrutement OR "offre d'emploi")
```

Ordre : `NOT`, puis `AND`, puis `OR`. Les expressions entre guillemets correspondent à une suite de mots ; `*` est accepté uniquement à la fin d’un terme. Les accents et la casse sont ignorés. Les mots isolés correspondent à des mots entiers. Les apostrophes typographiques et droites restent distinctes. Le moteur n’exécute jamais l’équation comme du code ou une requête SQL.

Dans **Axes et filtres**, l’option **Inclure le texte intégral de la page** ajoute le texte principal au titre et à l’extrait RSS pour cet axe. Elle est désactivée par défaut et peut rendre la collecte plus lente. Les menus, scripts, en-têtes et pieds de page sont exclus de l’extraction lorsque leur balisage le permet. Aucun modèle IA n’est utilisé pour filtrer. Une page inaccessible ou trop courte produit un résultat **Non vérifié** pour cet axe, jamais une décision basée silencieusement sur le seul RSS (notamment avec NOT). Les autres axes restent évalués normalement. Les incidents sont affichés sur la source. Le texte des articles retenus est conservé et réutilisé pour les tests, les reclassements et les résumés. Chaque collecte relit les pages et mutualise les téléchargements entre axes et sources.

Le test d’un axe porte sur les 50 derniers articles stockés et utilise uniquement le texte déjà récupéré ; si celui-ci manque, le résultat est **Non vérifié**. Le reclassement récupère les textes manquants en arrière-plan et préserve le classement existant en cas d’échec. Le test d’un flux récupère aussi les pages lorsque nécessaire, sur dix entrées et avec un budget de durée limité ; les pages non traitées sont signalées. Les collectes limitent également la durée consacrée aux pages ; relancer permet de retenter les pages non vérifiées. Le test d’un flux permet d’examiner les dix premiers articles du flux avant leur filtrage. **Enregistrer et reclasser** réapplique l’axe aux articles déjà stockés, sans toucher aux numéros archivés. Les articles RSS rejetés ne sont pas conservés dans une seconde base ; une nouvelle collecte pourra les récupérer s’ils figurent encore dans le flux.

Le calendrier se règle par fréquence, heure et jour. Le mode avancé accepte cinq champs cron : minute, heure, jour du mois, mois, jour de semaine. Exemples :

| Expression | Fréquence |
|---|---|
| `0 8 * * *` | Tous les jours à 08:00 |
| `0 8 * * 1` | Le lundi à 08:00 |
| `0 8 * * 6` | Le samedi à 08:00 |
| `0 */6 * * *` | Toutes les six heures |

Le fuseau s’applique à chaque espace, y compris lors des changements d’heure ; préférer des horaires éloignés du changement nocturne. Les dates de consultation utilisent le fuseau de l’espace. Si la machine est éteinte, une collecte de rattrapage est déclenchée au prochain démarrage, sans recréer toutes les occurrences manquées. Les articles disparus des flux pendant l’arrêt ne peuvent pas être retrouvés.

## Connexion Gmail

1. Créer un projet dans Google Cloud et activer Gmail API.
2. Configurer l’écran de consentement OAuth et autoriser les comptes de test si le projet est en mode test.
3. Créer un client OAuth **Application Web** avec l’URI de redirection exacte `http://localhost:8000/gmail/retour/`.
4. Copier son identifiant et son secret dans `GOOGLE_CLIENT_ID` et `GOOGLE_CLIENT_SECRET` du `.env`.
5. Vérifier que `PUBLIC_URL` correspond à l’adresse utilisée, puis recréer les services applicatifs :

```text
docker compose up -d --force-recreate web worker
```

6. Dans les paramètres de l’espace, cliquer **Connecter Gmail** et autoriser le compte expéditeur.

Le logiciel demande l’autorisation d’envoi et l’identité e-mail. Il ne lit pas la boîte de réception. Le jeton de renouvellement est chiffré au repos à partir de `SECRET_KEY`. Ne pas changer cette clé sans stratégie de sauvegarde : les connexions Gmail existantes deviendraient illisibles. Les autorisations de test Google peuvent expirer ; reconnecter le compte si nécessaire. Les quotas Gmail restent applicables.

Les destinataires sont placés en copie cachée, avec l’expéditeur dans le champ À. Les diffusions sont prévues pour une petite équipe ou liste, dans les limites de Gmail ; cette V1 ne gère pas les campagnes massives ni les retours de livraison individuels. Un envoi accepté par l’API ne garantit pas la réception dans toutes les boîtes.

En cas de résultat incertain après la demande d’envoi, la newsletter passe à **Envoi à vérifier** et réserve ses articles. Vérifier manuellement le dossier Envoyés, puis confirmer dans l’application si le message est parti. Aucune relance automatique d’un envoi incertain n’est effectuée.

Documentation de référence : https://developers.google.com/workspace/gmail/api/auth/web-server

## Mode local sans Docker (développement)

Python 3.12 ou ultérieur :

```powershell
.\demarrer-local.ps1
```

Ce mode utilise SQLite pour les données et pour la file des tâches, tout en gardant le même code applicatif. Le script crée son environnement Python, initialise la base, collecte les fichiers statiques et lance un worker ainsi que le serveur local. Ctrl+C arrête le serveur et le worker lancé par le script. Ne pas exécuter plusieurs lanceurs simultanément.

Les paramètres peuvent être fournis par variables d’environnement. Le `.env` est destiné à Docker Compose et n’est pas chargé automatiquement en mode Python direct. Ollama doit alors fonctionner sur `http://127.0.0.1:11434`, ou à l’adresse définie dans `OLLAMA_URL`. La version locale reste utilisable pour la rédaction manuelle sans Ollama.

Pour ajouter des exemples fictifs, après création de son compte :

```text
python manage.py demo VOTRE_IDENTIFIANT
```

Les sources de cet espace sont désactivées. Aucun envoi et aucune collecte ne sont lancés par cette commande.

## Sauvegarde et restauration

Les sauvegardes contiennent les comptes, les destinataires, les newsletters et la clé permettant de déchiffrer les jetons Gmail. Les conserver dans un emplacement protégé. Sauvegarder séparément `.env` de façon sûre. Les modèles Ollama peuvent être téléchargés à nouveau.

Pour une sauvegarde cohérente Docker, arrêter les écritures :

```text
docker compose stop web worker
docker compose run --rm --no-deps web python manage.py backup /app/data/sauvegarde.zip
docker compose cp web:/app/data/sauvegarde.zip ./sauvegarde.zip
docker compose start web worker
```

Pour restaurer sur une **nouvelle installation**, utiliser la même `SECRET_KEY` (disponible dans `secret.txt` à l’intérieur de l’archive), initialiser la nouvelle base puis importer :

```text
docker compose up -d db redis
docker compose run --rm web python manage.py migrate --noinput
```

Mettre `sauvegarde.zip` dans ce dossier, puis monter uniquement cette archive pour la restauration :

```text
docker compose run --rm -v ./sauvegarde.zip:/restore.zip:ro web python manage.py restore /restore.zip
docker compose up -d
```

La commande refuse une base possédant déjà des utilisateurs ou des espaces. Les envois interrompus sont placés à vérifier et ne sont pas relancés automatiquement. Sur Windows, si Docker exige un chemin absolu pour le montage, utiliser le chemin complet de l’archive à gauche de `:/restore.zip:ro`.

## Vérification et limites connues

```text
python manage.py check
python manage.py test veille
docker compose config --quiet
```

Les tests couvrent le filtrage, l’isolation, les doublons, la sélection, les conflits d’édition, les archives, la réservation des articles, les erreurs d’envoi, la génération concurrente, le calendrier, le chiffrement et la sauvegarde. Les appels Gmail et Ollama y sont simulés : aucun message réel n’est envoyé.

Cette livraison a été exécutée avec SQLite et vérifiée dans le navigateur local. La configuration Compose est validée syntaxiquement. Le moteur Docker n’étant pas disponible pendant le développement, la construction des images et les tests d’intégration PostgreSQL/Redis restent à exécuter. Ollama et Gmail n’ont pas été testés avec un modèle et un compte réels.

Autres limites de cette V1 : extraction HTML simple (les pages dynamiques et payantes peuvent échouer), détection des doublons par URL et identifiant RSS, sans analyse sémantique ; pas d’édition simultanée en temps réel ; personnalisation par titre, introduction, couleur et logo, sans éditeur graphique libre. Les résumés doivent être relus avant diffusion.

Les interfaces et modèles sont séparés des modules collecte, filtrage, génération et diffusion dans `veille/`. Le stockage métier et les réservations restent en base ; Redis sert uniquement à l’ordonnancement. Pour un serveur accessible au-delà de l’ordinateur local, prévoir un nom de domaine, HTTPS, les valeurs `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `PUBLIC_URL`, `HTTPS=1` et une terminaison HTTPS correctement configurée. Les en-têtes de proxy doivent provenir exclusivement de ce proxy. Ne pas exposer directement le serveur de développement.

Le code neuf n’inclut pas de copie des workflows ni des données personnelles du dépôt d’origine. L’identité « Athéna » est conservée pour le projet. Une licence de diffusion devra être choisie avec les titulaires du projet avant publication.

### Collecte et disponibilité de l’IA

La lecture RSS et les équations booléennes ne nécessitent pas Ollama. Pour collecter sans IA, désactiver **Suggestions de mots-clés** dans les paramètres de l’espace. Si cette option est active, le modèle configuré est vérifié une fois avant la collecte : un modèle absent ne bloque pas les articles et aucune série de tâches IA vouées à l’échec n’est créée. Le diagnostic Ollama vérifie aussi ce modèle précis. Un modèle absent est désormais expliqué clairement au lieu d’un simple message HTTP 404.

En filtrage intégral, les pages sont récupérées par groupes de quatre requêtes parallèles, toujours avec les contrôles d’accès aux adresses publiques et les limites de taille et de durée. La progression de chaque source est enregistrée dans Traitements (bouton Actualiser). La durée dépend des sites et du nombre de pages. Aucun modèle n’est téléchargé automatiquement.

### Suivi automatique de la collecte

Le bandeau de chaque espace affiche désormais une barre de progression, actualisée environ toutes les deux secondes pendant une collecte sans recharger la page ni les formulaires. La première phase lit les flux pour déterminer le total, puis l’analyse affiche les compteurs **examinés**, **retenus** et **nouveaux**. Les entrées RSS examinées incluent les doublons entre flux ; les retenus sont des articles uniques correspondant aux équations de la collecte en cours, déjà présents en base ou nouveaux ; les nouveaux sont uniquement les ajouts. Les anciens articles conservés en base ne sont donc pas tous nécessairement retenus à nouveau. La barre suit les articles traités, pas une estimation du temps restant. Les textes intégraux sont téléchargés par groupes de quatre, ce qui peut provoquer des pauses suivies de plusieurs mises à jour rapides.

Le résultat final reste affiché et les erreurs de sources sont signalées. Le tableau Traitements met également à jour l’état et le détail de la collecte visible. En cas de coupure du suivi, un message est affiché et une nouvelle tentative est effectuée automatiquement. La collecte continue côté serveur. Le suivi est réservé aux membres de l’espace. Les anciennes collectes ne disposant pas de compteurs gardent leur message historique.

## Sources web sans RSS — ajout du 11 décembre 2026

Dans **Sources**, choisir **Site sans RSS — nouveaux articles** pour une rubrique ou une page de résultats. Le logiciel découvre les liens du même site, puis extrait chaque page dans la limite de 1 à 50 liens par passage (15 par défaut). Les équations utilisent le titre et l’extrait ; l’option **Inclure le texte intégral de la page** d’un axe ajoute le contenu extrait. La collecte web lit le contenu même si l’axe n’utilise que son extrait. Une lecture impossible est signalée comme non vérifiée ; elle n’est jamais validée par un NOT évalué sur du texte manquant.

Le bouton **Tester la source** examine au maximum dix pages sans créer d’article ni d’historique. L’aperçu affiche le titre, le lien, le résultat du filtre et les 1 200 premiers caractères du texte extrait. Le filtrage intégral utilise l’ensemble du texte, pas seulement l’aperçu. Une modification des paramètres masque les résultats devenus anciens et invite à retester.

**Affiner la détection** contient des réglages facultatifs : zone CSS des liens, zone CSS du texte et chemin des articles. Des préréglages sont intégrés pour `edu.ge.ch/sem`, `eric.ed.gov` et `techlearning.com`. Ils sont appliqués lors de l’ajout d’une de ces sources ; chaque installation choisit ses axes et active ses propres sources.

Le mode **Page unique — suivre ses changements** compare le texte d’une URL précise. **Historique des pages** affiche les trente versions les plus récentes, leur texte et les différences avec la version précédente de la même URL. Le texte est enregistré avant le filtrage, y compris pour les pages écartées. Seules les modifications créent une nouvelle version. Les trente versions sont une limite d’affichage, pas de conservation : prévoir une rétention pour les usages volumineux. Une page déjà diffusée reste définitivement exclue d’une nouvelle newsletter dans cet espace. Une modification d’une page unique encore utilisée dans un brouillon signale le résumé à relire.

La lecture ne nécessite ni IA, ni compte tiers, ni service Docker supplémentaire. Elle respecte les exclusions robots.txt, refuse les pages locales/privées, contrôle les redirections et limite la réponse à 2 Mo. Les lectures d’articles sont regroupées par quatre au maximum. Une absence robots.txt en HTTP 404/410 autorise la lecture ; une erreur différente ne vaut pas autorisation.

### Couverture et limites

- Seule la page de rubrique fournie est parcourue : pas de pagination automatique. La première collecte inclut les articles déjà visibles. Des publications qui n’apparaissent pas sur cette page ou au-delà de la limite peuvent manquer.
- HTML public uniquement : pas de connexion, de rendu JavaScript, de contournement de contrôle d’accès ou de lecture de PDF. Une structure de site modifiée peut nécessiter d’ajuster les zones.
- ERIC : les notices, métadonnées et résumés sont lus ; ce n’est pas le texte intégral des publications scientifiques. Les URL sont normalisées par identifiant de notice. Une veille exhaustive des nouvelles notices demanderait un connecteur d’API dédié.
- Le suivi d’une page compare le texte, pas son aspect. Affiner la zone suivie permet de limiter le bruit des compteurs ou dates. Les changements restent consultables dans l’historique ; aucune notification individuelle automatique n’a été ajoutée.
- Un même article reste unique par URL normalisée et espace. Les URL différentes d’un même contenu ne font pas l’objet d’un dédoublonnage sémantique.

### Vérification de cet ajout

91 tests automatisés réussis ; migration 0005 appliquée localement et absence de migration manquante. Essais réels : SEM, 9 liens testés, 8 pages lisibles et 1 contrôle d’accès ; ERIC, 15 notices détectées, 10 lues ; Tech & Learning, 10 articles détectés et lus. L’axe de contrôle bilingue était temporaire et n’a pas modifié les équations de l’utilisateur. Les résultats ne mesurent pas une couverture exhaustive de ces sites.

L’étude sourcée des 13 solutions et les priorités proposées sont dans [l’étude comparative](docs/etude-veille-et-evolutions.html). La construction et l’exécution Docker PostgreSQL/Redis restent à valider lorsque le moteur Docker est disponible.

## Supprimer des articles de la collecte

Le lien **Supprimer** est disponible sur chaque carte et sur la fiche d’un article. Une page de confirmation présente les articles concernés avant leur déplacement dans la corbeille. Pour plusieurs articles, cocher leurs cases puis choisir **Supprimer la sélection** dans la barre du bas. Cette opération porte sur la sélection enregistrée de votre compte, y compris sur plusieurs pages, dans l’espace courant.

Les articles supprimés disparaissent du fil, de ses vues **Tous** et **Diffusés**, des sélections de tous les membres et des tests d’axes. Leur URL reste connue : une collecte RSS ou web ultérieure ne les fait pas réapparaître. Les membres de l’espace peuvent les retrouver via **Corbeille**, en haut de la liste, et utiliser **Restaurer**. Un article restauré n’est pas automatiquement sélectionné.

Les articles présents dans un brouillon, un envoi en cours ou un envoi à vérifier sont protégés. Retirer d’abord l’article du brouillon permet ensuite sa suppression. Une sélection mixte supprime les articles disponibles et indique combien restent protégés. Les newsletters diffusées et leur HTML archivé sont conservés. Restaurer un article déjà diffusé ne permet pas de le réutiliser dans une nouvelle newsletter.

Le déplacement dans la corbeille est réversible : les données de l’article et les historiques de pages restent conservés jusqu’au vidage définitif décrit ci-dessous. Les opérations sont limitées aux membres de l’espace et protégées contre les requêtes sans confirmation ou sans protection CSRF. Migration 0006. 103 tests automatisés réussis, avec vérification navigateur de la suppression individuelle, de la restauration et de la suppression de deux articles fictifs. Aucun article réel supprimé pendant les essais.

## Actions groupées et suppression d’un espace

### Tout sélectionner

Le bouton **Tout sélectionner (N)**, au-dessus de la liste des articles, remplace la sélection de votre compte dans l’espace par tous les résultats sélectionnables des filtres actuels, sur toutes les pages. Il applique exactement les mêmes critères de recherche, axes, sources, dates et statut que la liste. Sans filtre et avec le statut **Disponibles**, il sélectionne tous les articles disponibles de cet espace. Le statut **Tous** inclut aussi les articles diffusés ; les articles réservés pour un envoi restent exclus.

Choisir ensuite **Supprimer la sélection** et confirmer. Les articles d’un brouillon ou d’un envoi restent protégés. L’écran de confirmation présente le nombre total, les cinquante premiers titres au maximum et le nombre de titres supplémentaires. La sélection confirmée est signée et liée à votre compte et à l’espace ; elle expire après une heure. Ajouter des articles à la sélection après l’ouverture de la confirmation ne les ajoute pas à cette suppression. Le formulaire peut traiter plus de mille articles sans dépasser la limite du nombre de champs.

La sélection reste également utilisable pour préparer une newsletter : un compteur indique séparément combien d’articles sélectionnés y sont éligibles. Un article déjà diffusé peut être supprimé de la collecte, mais ne peut pas être réutilisé dans un nouveau numéro. Les écritures de cases à cocher en attente sont terminées avant les actions sur la sélection.

### Vider la corbeille

Dans **Corbeille**, choisir **Vider la corbeille**. La confirmation porte sur toute la corbeille de cet espace, même si des filtres en masquent une partie. Cocher la confirmation puis utiliser **Vider définitivement la corbeille**. Les articles ne peuvent alors plus être restaurés : leurs titre, extrait, texte, mots-clés, classement et historiques de pages sont effacés. Les newsletters déjà archivées conservent leur HTML et les résumés diffusés.

Un repère interne minimal conserve l’URL, les identifiants de flux et le statut de diffusion afin d’empêcher une nouvelle collecte ou une réutilisation de l’article. Ce repère n’apparaît ni dans la collecte ni dans la corbeille. Les nouveaux articles mis à la corbeille après l’ouverture de la confirmation ne sont pas concernés. Les articles encore référencés dans un brouillon ou réservés pour un envoi restent protégés. Le vidage attend la fin des traitements en cours.

### Supprimer un espace de veille

L’action **Supprimer cet espace** est accessible depuis **Mes espaces**, sous la carte de la veille, et depuis **Paramètres**. Une page récapitule les articles (corbeille comprise), sources, axes, destinataires et newsletters qui disparaîtront. Saisir le nom exact de l’espace et cocher la confirmation avant **Supprimer définitivement cet espace**.

Cette suppression concerne toute l’équipe et efface aussi les archives de newsletters de cet espace. Les comptes individuels et les autres espaces restent conservés. Les traitements en attente sont annulés ; les rappels de tâches déjà dans la file deviennent sans effet. La suppression est refusée pendant un traitement ou tant qu’un envoi est en cours ou incertain. Les courriels déjà envoyés ne sont pas supprimés de Gmail.

Ces actions nécessitent une appartenance à l’espace et une requête POST protégée par CSRF. Aucun changement n’est effectué pendant l’affichage des confirmations. Migration 0007. Validation : 120 tests automatisés réussis, dont une sélection/suppression de 1 006 articles, la protection des archives et la suppression complète d’un espace fictif avec ses dépendances. Vérification navigateur sur un espace de démonstration : sélection de 25 articles sur deux pages et affichage des confirmations de vidage et de suppression d’espace. Les mutations définitives ont été testées dans la base de tests uniquement.
