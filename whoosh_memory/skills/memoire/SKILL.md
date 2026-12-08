---
name: memoire
description: "Retrouver ce qui a été dit ou décidé dans les conversations passées et mémoriser une information durable avec la mémoire locale whoosh-memory."
version: 0.11.2
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Search, Recall]
    related_skills: [whoosh-memory:collections, whoosh-memory:veille, whoosh-memory:diagnostic]
---

# Mémoire locale (whoosh-memory)

La mémoire locale indexe les échanges des conversations, les entrées de `MEMORY.md` / `USER.md` et les
notes enregistrées avec `whoosh_add`. Avant chaque tour, les extraits les plus proches du message sont
déjà injectés dans ton contexte (bloc « Souvenirs ») : ne relance pas une recherche pour ce qui y figure.

## Quand chercher

- L'utilisateur fait référence au passé : « comme la dernière fois », « tu te souviens », « ce qu'on a
  décidé pour… », « le fichier dont je t'ai parlé ».
- Tu as besoin d'un détail précis (nom, chiffre, commande, date) que le bloc « Souvenirs » ne donne pas.
- Avant de reposer une question à l'utilisateur sur un sujet déjà traité.

Ne cherche pas pour une question générale qui ne dépend pas de l'historique.

## Procédure

1. **Chercher** : `whoosh_search(query="mots précis du sujet", limit=5)`.
   - Utilise des mots qui figureraient dans le texte d'origine (noms propres, termes techniques), pas
     une question entière.
   - Filtres : `platform="telegram"`, `author="david"` (identifiant ou nom), `since="2026-11-01"`,
     `until="2026-11-30"`, `this_chat=true` (seulement cette conversation).
   - Pas de résultat : reformule une fois avec d'autres mots (synonymes, terme anglais), élargis la
     période, puis dis honnêtement que tu ne retrouves rien.
2. **Lire** : un résultat est un extrait. Pour le contexte complet, `whoosh_open(id="...")`, puis
   `offset` pour la suite d'un long document (`max_chars` jusqu'à 20000).
3. **Répondre** en citant ce que tu as retrouvé (date, conversation) ; distingue ce qui vient de la
   mémoire de ce que tu déduis.

## Mémoriser

- `whoosh_add(title="Décision serveur photos", content="...")` pour une information durable que
  l'utilisateur te demande de retenir ou qui servira plus tard (décision, réglage, procédure validée).
- Écris une note autonome : qui, quoi, quand, pourquoi, compréhensible sans la conversation.
- Les préférences et faits personnels stables vont plutôt dans `MEMORY.md` / `USER.md` (outil mémoire
  de Hermes) : ils sont indexés automatiquement.
- Pour un corpus (documents, synthèses d'un sujet), utilise une collection
  (skill `whoosh-memory:collections`) plutôt que des notes isolées.

## Oublier

`whoosh_forget(id="...")` supprime un document ; `whoosh_forget(path="...")` tous ceux d'un chemin.
Fais-le quand l'utilisateur demande d'oublier quelque chose, après avoir retrouvé l'id avec
`whoosh_search`, et confirme ce qui a été supprimé.

## Confidentialité (appliquée par le plugin)

- Dans une conversation partagée (groupe, canal, fil), tu ne retrouves que ce qui a été dit **dans
  cette conversation**, même pour un admin : tout le groupe lit ta réponse.
- En privé, un utilisateur non admin ne retrouve que ses propres échanges ; un admin voit tout.
- Ne contourne pas ces règles (par exemple en lisant les fichiers d'index) et ne répète pas dans un
  groupe ce qu'un utilisateur t'a confié en privé.
