---
name: veille
description: "Enregistrer des sources de veille (articles, annonces, tendances) dans l'index whoosh-memory, typiquement depuis une tâche cron, et les retrouver par thème ou par date."
version: 0.11.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Research, Trends, Cron]
    related_skills: [whoosh-memory:memoire]
---

# Veille

L'index de veille garde une fiche par URL : titre, résumé, points clés, thèmes, date de publication.
Les fiches récentes sont favorisées dans les recherches, et les plus pertinentes peuvent être injectées
avant les tours (réglage `veille_prefetch`). Les fiches trop anciennes sont purgées
(`veille_max_age_days`).

## Enregistrer (agent de veille, souvent en cron)

Pour chaque source retenue :

```
whoosh_veille_add(url="https://…", title="…",
  summary="2 à 5 phrases avec tes propres mots",
  key_points=["fait 1", "fait 2"], topics=["ia", "raspberry"],
  published_at="2026-12-05", lang="fr")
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

## Retrouver

- `whoosh_veille_search(query="modèles vision légers", since_days=30)`.
- Sans `query` : les fiches les plus récentes, filtrables par `topics=["ia"]` et `since_days`.
- Pour une synthèse (« quoi de neuf sur… »), regroupe par thème, signale les sujets mentionnés plusieurs
  fois (compteur) et donne l'URL de chaque source.
