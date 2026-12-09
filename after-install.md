## whoosh-memory installé

Mémoire locale de l'agent (conversations, skills, veille, collections de fichiers et de photos), sur
whoosh-ng.

**Pour l'utiliser dans ce profil**

1. `hermes plugins enable whoosh-memory`
2. `hermes config set memory.provider whoosh-memory`
3. Redémarrer la passerelle (`hermes gateway restart`).
4. Interface : dans le Webapp ou Hermes Desktop, activer la partie interface du plugin dans
   **Capacités › Plugins** ; le bouton **Whoosh Memory** apparaît dans la barre latérale et les
   réglages dans **Paramètres › Plugins**. Avec l'ancien dashboard, l'onglet apparaît dans la section
   « Plugins » après `curl http://127.0.0.1:9119/api/dashboard/plugins/rescan`.

Le toolset `memory` doit être actif pour que l'agent reçoive les outils `whoosh_*`.

**Code mode (facultatif, recommandé)**

Si le plugin **codemode** est activé, whoosh-memory le détecte au démarrage et lui ajoute ses outils de
recherche (`wm_skill_search`, `wm_collection_search`, `wm_veille_search`, `wm_veille_add`) :
l'agent peut alors enchaîner appels MCP et recherches dans un seul script et ne renvoyer que le résultat
(moins de tokens et d'allers-retours).

Sans codemode, tout fonctionne normalement. Pour l'ajouter :
`hermes plugins install junbo-hh/hermes-codemode --enable`, puis redémarrer Hermes.
