---
name: photos
description: "Indexer un dossier de photos décrites par un modèle de vision selon des champs choisis (tenue, lieu, niveau…), suivre la description par lots et retrouver des images par critères."
version: 0.12.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Photos, Vision, Index]
    related_skills: [whoosh-memory:collections, whoosh-memory:diagnostic, whoosh-memory:code-mode]
---

# Collections de photos

Une collection de photos associe à chaque image une **fiche** dont les champs sont choisis par
l'utilisateur. Le modèle de vision configuré (Hermes, serveur MCP comme moondream, ou API compatible
OpenAI) remplit la fiche ; elle est ensuite indexée et filtrable.

## Créer

1. Vérifie que le modèle de vision répond : `whoosh_vision_test(path="/chemin/une_photo.jpg")`.
   En cas d'erreur, voir le skill `whoosh-memory:diagnostic`.
2. Fais préciser à l'utilisateur les informations utiles (ou propose-en, puis fais valider) et donne une
   **fiche d'exemple** dans `photo_schema` :

   ```
   whoosh_collections(action="create", name="lina",
     description="Photos de Lina (personnage IA) : tenues, lieux, ambiance",
     paths=["/opt/data/photos/lina"],
     photo_schema={"contexte": "cabine / extérieur / lit / etc.",
                   "tenue": "description de la tenue",
                   "niveau": "soft / suggestif / sensuel / nsfw",
                   "mots_cles": ["hiver", "selfie"],
                   "description_courte": "une phrase"},
     prompt="La personne sur les photos est Lina, un personnage IA. Réponds en français.",
     limit=20)
   ```

   | Valeur d'exemple | Type | Recherche |
   |---|---|---|
   | `"a / b / c"` | liste de choix | valeur exacte |
   | `"a / b / etc."` ou autre texte | texte libre (le texte guide le modèle) | mots dans le champ |
   | liste `[...]` | mots-clés | tous les mots demandés |
   | nombre | nombre | valeur ou intervalle |

   - Préfère des listes de choix pour ce qui sert à filtrer (niveau, saison, cadrage) : le modèle ne
     peut répondre qu'une des valeurs.
   - Une collection a au plus 30 champs ; `filename` et `path` sont ajoutés automatiquement.
3. **Consigne** (`prompt`) : contexte et style. `prompt_mode="complete"` (défaut) l'ajoute avant les
   consignes des champs ; `prompt_mode="replace"` l'envoie seule, pour un petit modèle (moondream) qui
   répond en texte libre : la réponse va alors dans le champ dont le nom contient « description ».
   `{champs}` dans la consigne est remplacé par la liste des champs.

## Décrire par lots

- `whoosh_collections(action="index", name="lina", limit=50)` décrit au plus `limit` images (défaut :
  réglage `photos_batch_size`). En session normale le lot tourne en arrière-plan ; en cron, il se fait
  pendant l'appel.
- Suis l'avancement avec `whoosh_collections(action="list")` (`last_scan` : `described`, `cached`,
  `pending`, `errors`) ou dans la page Whoosh Memory (Webapp, Hermes Desktop).
- Relance tant que `pending` > 0. Pour un gros dossier, propose une tâche cron qui appelle
  `whoosh_collections(action="index", name="lina", limit=100)` toutes les heures.
- Les descriptions sont mises en cache par empreinte : une photo renommée ou déplacée n'est pas
  redécrite. Ajouter un champ ou changer la consigne (`action="update"`) relance les descriptions ;
  changer le type d'un champ est refusé (créer un nouveau champ).
- `errors` : images illisibles ou modèle injoignable ; elles sont réessayées au passage suivant.
  Des `warnings` signalent une valeur hors liste ou une réponse en texte libre.

## Chercher

- Par critères : `whoosh_collection_search(collections=["lina"], where={"niveau": "soft",
  "mots_cles": ["plage"]})`. Liste de choix : une valeur ou une liste (l'une d'elles) ; mots-clés : un
  mot ou une liste (tous) ; nombre : `{"min": 2, "max": 5}`.
- Par texte : `query="robe rouge coucher de soleil"`, combinable avec `where`.
- Sans `query`, les résultats sont triés de la plus récente à la plus ancienne.
- Le résultat donne `path`, `filename` et `fields`. Pour montrer une image, utilise son `path` avec
  l'outil d'envoi de fichier de la plateforme.

Pour parcourir beaucoup de résultats ou enchaîner plusieurs recherches, passe par un script codemode
(skill `whoosh-memory:code-mode`, outil `wm_collection_search`) et ne renvoie que les champs utiles
(`fields`).

## Règles

- N'invente jamais une valeur de champ : réponds avec ce que contient la fiche, ou dis qu'elle est vide.
- Respecte le niveau demandé : si l'utilisateur ou la conversation (groupe, mineurs possibles) impose une
  limite, filtre avec `where` et ne propose pas d'images au-delà.
- Créer, modifier ou indexer une collection demande un admin ou un agent autorisé (cron, sous-agent) ;
  les collections de photos ne sont jamais injectées automatiquement dans le contexte.
