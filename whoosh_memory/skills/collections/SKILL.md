---
name: collections
description: "Créer et alimenter des index whoosh-memory dédiés à un contenu précis (dossiers de fichiers, notes produites par l'agent) puis y chercher."
version: 0.10.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Search, Index, Documents]
    related_skills: []
---

# Collections whoosh-memory

Une **collection** est un index dédié à un contenu précis : la documentation d'un client, les
contrats d'un dossier, des notes de veille sur un sujet… Elle a un nom, une description (qui te dit
quand y chercher), des sources (dossiers ou fichiers) et des filtres.

## Quand l'utiliser

- On te demande d'« indexer », de « rendre cherchable » ou de « mémoriser » un dossier ou un ensemble
  de fichiers précis.
- Tu dois retrouver une information dans un corpus déjà indexé : cherche d'abord avec
  `whoosh_collection_search`, avant de relire les fichiers un par un.
- Tu produis un contenu réutilisable (synthèse, procédure, compte rendu) qui doit pouvoir être
  retrouvé plus tard : dépose-le avec `whoosh_collection_add`.

## Procédure

1. **Lister l'existant** : `whoosh_collections(action="list")`. Réutilise une collection existante
   si son objet correspond, plutôt que d'en créer une nouvelle.
2. **Créer** : `whoosh_collections(action="create", name="clients-acme", description="Documentation
   et échanges du client ACME : contrats, comptes rendus, procédures", paths=["/opt/data/docs/acme"],
   extensions=[".pdf", ".docx", ".md"], exclude=["archives/*"])`.
   - Nom : minuscules, chiffres, `-` ou `_`, de 2 à 40 caractères.
   - La description doit dire **quoi** et **quand** : c'est elle que lira l'agent qui cherchera ensuite.
   - Les chemins doivent se trouver sous une racine autorisée (`collections_allowed_roots`) ; en
     Docker, un dossier de l'hôte doit d'abord être monté dans le conteneur.
3. **Indexer** : `whoosh_collections(action="index", name="clients-acme")`. L'indexation est
   incrémentale : seuls les fichiers nouveaux ou modifiés sont retraités. `full=true` reconstruit tout.
4. **Vérifier** : `whoosh_collections(action="list")` affiche le nombre de documents et le dernier
   scan (fichiers indexés, erreurs, fichiers vides).
5. **Chercher** : `whoosh_collection_search(query="pénalités de retard", collections=["clients-acme"])`.
   Sans `collections`, la recherche porte sur toutes les collections accessibles.

## Collections de photos

1. **Créer** avec `photo_schema` : les champs que le modèle de vision doit remplir pour chaque image.
   Une fiche d'exemple suffit : `"soft / suggestif / nsfw"` devient une liste de choix, une liste
   devient des mots-clés, un autre texte devient un champ libre (le texte guide le modèle ; ajouter
   « etc. » garde la liste ouverte).
   Option `prompt` : consigne propre à la collection (qui est sur les photos, langue, style) ;
   `prompt_mode="replace"` l'envoie seule à un petit modèle qui répond en texte libre.
2. **Décrire** : `whoosh_collections(action="index", name=..., limit=50)`. Les images sont décrites par
   lots ; `action="list"` montre `described`, `cached`, `pending` et `errors`. Relance `index` tant que
   `pending` n'est pas à 0 (ou laisse une tâche cron le faire).
3. **Chercher** : `whoosh_collection_search(collections=["lina"], where={"niveau": "soft",
   "mots_cles": ["plage"]})`, avec ou sans `query`. Le résultat donne le chemin de l'image et ses
   champs : n'invente pas de valeur qui n'y figure pas.

## Règles

- Créer, modifier, réindexer une collection ou y ajouter du contenu demande un **admin** (utilisateur
  listé dans `admin_user_ids`, ou session locale CLI, TUI ou desktop) ou un **agent autorisé**
  (contexte listé dans `collections_manager_contexts`, par défaut `cron` et `subagent`).
  Supprimer une collection (`action="drop"`, avec `confirm` égal au nom) est réservé aux admins.
- Les fichiers sensibles (`.env`, clés, `auth.json`, `credentials*`…) ne sont jamais indexés.
- Une collection `private=true` n'est visible que des admins et des agents autorisés.
- `recall=true` fait remonter automatiquement la collection avant chaque tour : réserve-le aux
  corpus courts et souvent utiles, sinon le contexte se remplit pour rien.
- Pour une réindexation régulière, crée une tâche cron qui appelle
  `whoosh_collections(action="index", name=...)` (avec le toolset `memory` activé).
