---
name: veille
description: "Enregistrer des sources de veille (articles, annonces, tendances) dans l'index whoosh-memory, typiquement depuis une tâche cron, et les retrouver par thème ou par date."
version: 0.12.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Research, Trends, Cron]
    related_skills: [whoosh-memory:memoire, whoosh-memory:code-mode]
---

# Veille

La veille est un type de collection (`kind="veille"`). Chaque collection de veille garde une fiche
par URL : titre, résumé, points clés, thèmes, date de publication. Les fiches récentes sont favorisées
dans les recherches, et les plus pertinentes peuvent être injectées avant les tours (réglage
`prefetch` de la collection). Les fiches trop anciennes sont purgées (`max_age_days`).

## Choisir ou créer la collection

- `whoosh_collections(action="list")` montre les collections de veille (`kind: veille`).
- Plusieurs sujets ? Une collection par sujet :
  `whoosh_collections(action="create", name="veille-ia", kind="veille", description="IA locale",
  settings={"half_life_days": 14, "prefetch": true})` (admin ou agent autorisé).
- Sans collection précisée, la fiche va dans la seule collection de veille ; s'il y en a plusieurs,
  passe `collection=…`.

## Enregistrer (agent de veille, souvent en cron)

Pour chaque source retenue :

```
whoosh_veille_add(url="https://…", title="…",
  summary="2 à 5 phrases avec tes propres mots",
  key_points=["fait 1", "fait 2"], topics=["ia", "raspberry"],
  published_at="2026-12-05", lang="fr",
  collection="veille-ia")
```

- Résume, ne recopie pas l'article ; pas de citation longue.
- `topics` : quelques thèmes courts et stables (toujours les mêmes mots d'une fois sur l'autre), en
  minuscules ; ce sont les filtres de recherche.
- `published_at` : date de publication de la source, pas la date du jour, si elle est connue.
- Renvoyer la même URL met la fiche à jour et augmente son compteur de mentions : c'est un signal de
  tendance, inutile de vérifier les doublons avant.
- Avant d'ajouter, `whoosh_veille_search(query=…, since_days=7)` évite de résumer deux fois le même
  sujet sous des URL différentes ; dans ce cas, enrichis plutôt la fiche existante (même URL).

Une tâche cron typique : « Cherche les nouveautés de la semaine sur <thèmes>, retiens les 5 à 10
sources les plus utiles et enregistre chacune avec whoosh_veille_add. » Le toolset `memory` doit être
activé pour la tâche.

Avec le plugin codemode, enregistre toutes les sources du passage dans un seul script avec
`wm_veille_add` (skill `whoosh-memory:code-mode`) : un appel au lieu d'un par source.

## Retrouver

- `whoosh_veille_search(query="modèles vision légers", since_days=30)`.
- Sans `query` : les fiches les plus récentes, filtrables par `topics=["ia"]` et `since_days`.
- Pour une synthèse (« quoi de neuf sur… »), regroupe par thème, signale les sujets mentionnés plusieurs
  fois (compteur) et donne l'URL de chaque source.
