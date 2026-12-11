# État de la version publiée

Version autonome d’Athéna Veille préparée le 11 décembre 2026 pour [NatlaPathai/veille](https://github.com/NatlaPathai/veille). L’ancienne application n8n reste dans [NatlaPathai/logi_veille_HEG](https://github.com/NatlaPathai/logi_veille_HEG).

## Fonctionnalités

- Comptes individuels, espaces de veille indépendants et travail en équipe.
- Sources RSS/Atom, découverte d’articles sur des rubriques HTML sans RSS et suivi de pages.
- Axes et équations booléennes, option de filtrage sur texte intégral et tests des sources.
- Collecte manuelle ou programmée, progression automatique et erreurs de lecture explicites.
- Articles uniques par espace, plusieurs sources et axes, recherche et sélection sur toutes les pages.
- Résumés et mots-clés via une IA locale Ollama facultative ; rédaction manuelle possible.
- Newsletters éditables, destinataires par listes, export HTML, Gmail et archives figées.
- Interdiction de réutiliser un article déjà diffusé, protection des brouillons et des envois.
- Suppression réversible d’articles, vidage définitif de la corbeille et suppression d’un espace avec confirmation.
- Historique textuel des pages, sauvegarde logique et restauration sur une installation vierge.
- Docker Compose (PostgreSQL, Redis, Ollama, web et worker) et mode de développement Python/SQLite.

## Vérifications

- 120 tests automatisés : filtres, accès entre espaces, doublons, sélection, tâches, calendriers, brouillons, archives, diffusion simulée, sauvegarde/restauration et suppressions.
- Sélection et suppression d’un ensemble de 1 006 articles dans les tests.
- Vérifications dans le navigateur sur des données fictives : sélection de plusieurs pages, prévisualisation des sources, corbeille et pages de confirmation.
- Démarrage du serveur et du worker en mode Python local ; contrôle Django et absence de migrations manquantes.
- Essais de lecture sur des sources RSS publiques, SEM Genève, ERIC et Tech & Learning. Une page bloquée reste non vérifiée.

## Vérifications restant à effectuer

- Construction et exécution de l’ensemble Docker avec PostgreSQL et Redis sur un moteur Docker disponible. La configuration Compose a été validée syntaxiquement ; le moteur n’était pas disponible lors des essais locaux.
- Installation du modèle Ollama et évaluation de sa qualité et de sa vitesse sur la machine cible.
- Connexion à un compte Gmail réel, autorisation OAuth et réception d’un courriel de test.
- Affichage de la newsletter et du logo dans les clients de messagerie utilisés.

## Limites

Lecture de HTML public uniquement : pas de rendu JavaScript, de connexion à des sites privés, de lecture de PDF ni de pagination automatique. ERIC fournit ici des notices et des résumés, sans récupération du texte des publications. Les zones d’extraction peuvent nécessiter une adaptation si un site change.

Les droits sont identiques entre membres d’un espace. Pas d’édition collaborative en temps réel, de dédoublonnage sémantique ni de purge automatique de l’historique. La corbeille conserve un repère minimal d’exclusion après vidage pour éviter la recollecte ; les newsletters déjà diffusées gardent leur archive.

SQLite local et PostgreSQL Docker utilisent des stockages distincts. Utiliser la sauvegarde logique et la même clé de chiffrement pour migrer les données ; consulter le README.

Le dépôt ne contient ni données utilisateur, ni sauvegardes, ni clés privées, ni configuration d’installation. Copier `.env.example` ou utiliser le script de configuration pour créer les paramètres de sa propre installation.
