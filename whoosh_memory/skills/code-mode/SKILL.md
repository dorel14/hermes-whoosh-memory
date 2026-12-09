---
name: code-mode
description: "Économiser des tokens : regrouper les appels MCP et les recherches whoosh-memory dans un seul script codemode qui filtre les résultats et ne renvoie que l'essentiel."
version: 0.13.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Tokens, MCP, Codemode, Efficiency]
    related_skills: [whoosh-memory:photos, whoosh-memory:veille, whoosh-memory:collections]
---

# Code mode : un script au lieu de vingt appels

Chaque appel d'outil coûte un aller-retour avec le modèle, et tout son résultat entre dans le
contexte. Avec le plugin **codemode** (outil `codemode`), tu écris un court script JavaScript qui
appelle les outils en boucle, filtre et agrège, et ne renvoie que la réponse finale.

## Quand l'utiliser

- 3 appels d'outils ou plus pour une même tâche (boucle sur des fichiers, des pages, des résultats).
- Résultats volumineux dont tu n'as besoin que d'une partie (liste de PR, pages web, fiches photos).
- Appels MCP en série : `tools.mcp__<serveur>__<outil>(args)` est toujours disponible dans le script.

Pour un seul appel simple, appelle l'outil directement : le script n'apporte rien.

## Outils whoosh-memory dans un script

Dans codemode, les outils de mémoire ont une version dédiée (si l'admin les a ajoutés à
`extra_tools`) :

| Outil | Usage |
|---|---|
| `tools.wm_skill_search({query, limit, category})` | chercher dans les skills |
| `tools.wm_collection_search({query, collections, where, fields, limit})` | collections non privées, photos comprises |
| `tools.wm_veille_search({query, topics, since_days, limit, collections})` | veille |
| `tools.wm_veille_add({url, title, summary, key_points, topics, published_at, lang, collection})` | enregistrer une source |

Les conversations (`whoosh_search`) n'y sont pas, pour des raisons de confidentialité : utilise
l'outil `whoosh_search` directement. `searchTools("mots")` et `describeTool(nom)` donnent les outils
disponibles et leur schéma.

## Exemples

Enregistrer plusieurs sources de veille en un seul appel :

```js
const sources = [ /* {url, title, summary, topics, published_at} préparés plus haut */ ];
const done = [];
for (const s of sources) {
  const r = tools.wm_veille_add(s);
  done.push(r.error ? `${s.url} : ${r.error}` : s.url);
}
return done;
```

Photos : ne renvoyer que les chemins et deux champs :

```js
const r = tools.wm_collection_search({collections: ["lina"], where: {niveau: "soft"},
                                      fields: ["tenue", "contexte"], limit: 20});
return r.results.map(x => `${x.filename} : ${x.fields.tenue} (${x.fields.contexte})`);
```

MCP en série, résultat réduit :

```js
const prs = tools.mcp__github__list_pull_requests({owner: "dorel14", repo: "whoosh-ng", state: "open"});
return prs.map(p => ({n: p.number, t: p.title, ci: p.mergeable_state}));
```

## Règles

- Le script ne voit ni fichiers ni réseau : tout passe par `tools.*`. Délai par défaut 30 s
  (paramètre `timeout`, 120 s au plus) ; pour une longue boucle, découpe en plusieurs scripts.
- Renvoie le minimum utile (`return`), pas les objets bruts.
- Une erreur d'outil lève une exception : entoure d'un `try/catch` dans une boucle pour ne pas perdre
  le travail déjà fait.
- Les approbations de Hermes s'appliquent aussi aux appels faits depuis le script.
