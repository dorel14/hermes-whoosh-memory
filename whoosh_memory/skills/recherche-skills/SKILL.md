---
name: recherche-skills
description: "Trouver le skill et la section qui répondent à un besoin (procédure, commande, exemple) en cherchant dans l'index des skills au lieu de lire les fichiers un par un."
version: 0.13.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Skills, Search]
    related_skills: []
---

# Recherche dans les skills

whoosh-memory indexe le contenu de tous les skills installés : description, chaque section de
`SKILL.md` et les fichiers annexes (scripts, références). Chercher dans l'index est bien plus rapide et
moins coûteux en contexte que d'ouvrir les fichiers.

## Procédure

1. `whoosh_skill_search(query="créer une pull request", limit=5)` ; option `category="devops"`
   (dossier parent du skill).
2. Le résultat donne le nom du skill, la section et un extrait. Charge le skill retenu avec
   `skill_view(name="…")` et suis sa procédure ; ne te contente pas de l'extrait pour une tâche
   en plusieurs étapes.
3. Rien de pertinent : reformule avec des mots que l'auteur du skill aurait utilisés (nom de l'outil,
   commande), puis fais sans skill.

## Index

- L'index se met à jour tout seul au démarrage et quand un skill change (vérification au plus toutes
  les 5 s avant une recherche) ; l'avancement est visible dans la page Whoosh Memory (Webapp, Hermes Desktop).
- Après l'installation de nombreux skills, ou si un skill récent n'est pas trouvé :
  `whoosh_reindex(target="skills")`, ou `full=true` pour tout reconstruire.
- Les skills désactivés dans Hermes ne sont pas indexés.
