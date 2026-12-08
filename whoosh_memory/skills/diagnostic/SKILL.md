---
name: diagnostic
description: "Vérifier l'état de whoosh-memory (index, mode dégradé, avancement) et configurer ou dépanner le modèle de vision utilisé pour les photos."
version: 0.12.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Diagnostics, Vision, Configuration]
    related_skills: [whoosh-memory:photos, whoosh-memory:memoire]
---

# Diagnostic et configuration

## État de la mémoire

`whoosh_stats` donne le moteur utilisé et le nombre de documents par type.

- `backend: bm25_pure` (ou mention de mode dégradé) : la bibliothèque whoosh-ng n'est pas chargée dans
  l'environnement de la passerelle. Ne l'installe pas toi-même avec pip dans l'environnement de Hermes :
  signale-le à l'admin, qui doit désactiver puis réactiver le plugin, ou lancer `hermes pm repair`, puis
  redémarrer la passerelle.
- Les outils `whoosh_*` n'existent que si le toolset `memory` est activé et que `memory.provider`
  vaut `whoosh-memory` pour ce profil. S'ils manquent, dis-le plutôt que de lire les index à la main.
- L'avancement des indexations (skills, collections, photos) et la taille des index sont visibles dans
  la page **Whoosh Memory** (barre latérale du Webapp ou de Hermes Desktop, ou section « Plugins » de
  l'ancien dashboard).

- Outils absents en conversation (Telegram…) : par défaut (`tools_profile = compact`), les outils de
  diagnostic (`whoosh_vision_test`, `whoosh_vision_mcp_list`, `whoosh_reindex`) ne sont proposés qu'en
  session locale (CLI, TUI, desktop) et `whoosh_veille_add` qu'en cron, sous-agent ou session locale.
  `diagnostic_tools = always` ou `tools_profile = full` les rend visibles partout.

- `whoosh_stats` contient `codemode` : `enabled`, `restart_required` (codemode activé mais pas encore
  chargé : il faut redémarrer Hermes), outils manquants (`missing`) et, si codemode est
  absent, ce que son installation apporterait (`hint`) — à transmettre à l'admin, pas à installer
  toi-même.

## Modèle de vision

Le backend se règle dans **Paramètres › Plugins › Whoosh Memory** (Webapp, Hermes Desktop) ou dans la
section **Réglages** de l'onglet de l'ancien dashboard
(`vision_backend`) : `hermes` (modèle vision de
Hermes), `mcp` (serveur MCP, ex. moondream) ou `openai` (API compatible OpenAI), `none` pour désactiver.

1. **Tester** : `whoosh_vision_test(path="/chemin/absolu/photo.jpg")` renvoie la description ou une
   erreur explicite.
2. **Serveur MCP** :
   - `whoosh_vision_mcp_list()` liste les serveurs MCP déclarés dans Hermes ;
     `whoosh_vision_mcp_list(server="linas-vision")` liste ses outils et leurs paramètres.
   - Réglages : `vision_mcp_server` (réutilise l'URL et l'authentification déclarées dans Hermes),
     `vision_mcp_tool` (outil qui décrit l'image), `vision_mcp_image_arg` (paramètre qui reçoit
     l'image), `vision_mcp_image_mode` (`base64`, `data_url`, `path` ou `url`), `vision_mcp_prompt_arg` (paramètre qui
     reçoit la consigne, ex. `question` ; vide = aucune consigne envoyée), `vision_mcp_prompt` (texte de
     la consigne par défaut).
   - Si le serveur tourne sur une autre machine et reçoit des chemins, `vision_mcp_path_map` fait la
     correspondance des dossiers.
3. **Erreurs courantes** : 401/403 → jeton ou en-tête d'authentification ; délai dépassé → augmenter
   `vision_timeout` ou réduire la taille des lots ; « outil inconnu » → vérifier `vision_mcp_tool` avec
   `whoosh_vision_mcp_list(server=…)` ; réponse vide → l'outil n'a pas reçu l'image (paramètre ou mode).

Ne modifie pas la configuration toi-même sans accord : propose les valeurs à régler dans l'interface
(onglet Whoosh Memory › Réglages ; les clés d'API y sont enregistrées dans le `.env` de Hermes).
