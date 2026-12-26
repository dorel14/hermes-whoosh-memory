# HERMES_CONTRACT.md

Contrat de `MemoryProvider` et de l'enregistrement mémoire, relevé à la source dans le code Hermes installé.

## Source de vérité

- `/opt/hermes/agent/memory_provider.py` (Hermes Agent v0.23.4, build 2026.9.24)
- `/opt/hermes/hermes_cli/plugins_manifest.py` (champs du manifeste connus)

## 1. `register_memory_provider`

- `ctx.register_memory_provider(provider)` — `hermes_cli/plugin_context.py:545`
- Le fournisseur doit être une instance de `MemoryProvider` (ou sous-classe).
- `register(ctx)` reçoit un `ctx` qui expose `register_memory_provider`.
- Chaque appel à `register()` doit créer une **nouvelle instance** (jamais de singleton) — voir le contrat de multiplexage dans `agent/memory_provider.py:84-107`.

## 2. `MemoryProvider` — signatures exactes (avec numéros de ligne)

Toutes les signatures sont copiées de `/opt/hermes/agent/memory_provider.py`.

### Attribut de classe

- `pre_compress_checkpoint_api_version = 1` (ligne 86) — passe à `PRE_COMPRESS_CHECKPOINT_API_VERSION` (valeur 2, ligne 37) si le fournisseur checkpointe durablement chaque `on_pre_compress()`.

### Propriété abstraite

- `name` → `str` (propriété, `@abstractmethod`, lignes 109-111)
  > Short identifier for this provider (e.g. 'builtin', 'honcho', 'hindsight').

### Méthodes abstraites (à implémenter obligatoirement)

- `is_available(self) -> bool` (@abstractmethod, ligne 117)
  > Configured, credentialed and ready? Gates activation; check config/deps only, no network.
- `initialize(self, session_id: str, **kwargs) -> None` (@abstractmethod, ligne 121)
  > `kwargs` inclut toujours `hermes_home` (chemin de stockage du profil, ne jamais durcir `~/.hermes`) et `platform`; peut inclure `agent_context` ("primary" | "subagent" | "cron" | "flush" — pas d'écriture pour les contextes non primaires), `agent_identity`, `agent_workspace`, `parent_session_id`, `user_id`, `user_id_alt`. Les builds agent passent aussi `resumed` (bool) et `message_count` (int).
- `get_tool_schemas(self) -> list[dict[str, Any]]` (@abstractmethod, ligne 166)
  > OpenAI function-calling schemas ({"name", "description", "parameters"}); [] if none.

### Méthodes concrètes avec implémentation par défaut (à surcharger si besoin)

- `unavailable_reason(self) -> str` (ligne 136) → `""`
- `system_prompt_block(self) -> str` (ligne 140) → `""`
- `prefetch(self, query: str, *, session_id: str = "") -> str` (ligne 144) → `""`
  > Formatted recall context for the upcoming turn ("" if none). Must be fast — recall in the background and return cached results; session_id scopes concurrent sessions.
- `queue_prefetch(self, query: str, *, session_id: str = "") -> None` (ligne 149) → `None`
- `recall_status(self) -> Optional[RecallStatus]` (ligne 152) → `None`
- `sync_turn(self, user_content: str, assistant_content: str, *, session_id: str = "", messages: Optional[list[dict[str, Any]]] = None, turn_author: Optional[dict[str, Any]] = None) -> None` (ligne 157) → `None`
- `handle_tool_call(self, tool_name: str, args: dict[str, Any], **kwargs) -> str` (ligne 169) → lève `NotImplementedError`
  > Handle one of this provider's tools; must return a JSON string.
- `shutdown(self) -> None` (ligne 173) → `None`
- `on_turn_start(self, turn_number: int, message: str, **kwargs) -> None` (ligne 178) → `None`
- `identity_signature(self) -> dict[str, Any]` (ligne 191) → `{}`
- `on_session_end(self, messages: list[dict[str, Any]]) -> None` (ligne 197) → `None`
- `on_session_switch(self, new_session_id: str, *, parent_session_id: str = "", reset: bool = False, rewound: bool = False, **kwargs) -> None` (ligne 200) → `None`
- `on_pre_compress(self, messages: list[dict[str, Any]]) -> str` (ligne 208) → `""`
- `on_delegation(self, task: str, result: str, *, child_session_id: str = "", **kwargs) -> None` (ligne 212) → `None`
- `get_config_schema(self) -> list[dict[str, Any]]` (ligne 215) → `[]`
  > Champs pour `hermes memory setup`: key, description, optional secret (va dans .env), required, default, choices, type (text | integer | number | boolean), minimum/maximum/step, url, env_var.
- `save_config(self, values: dict[str, Any], hermes_home: str) -> None` (ligne 222) → `None`
  > Plugins MUST either override this or use only env vars.
- `on_memory_write(self, action: str, target: str, content: str, metadata: Optional[dict[str, Any]] = None) -> None` (ligne 226) → `None`
  > action: add | replace | remove; target: memory | user; metadata: provenance.
- `backup_paths(self) -> list[str]` (ligne 236) → `[]`
- `on_profile_created(self, profile_name: str, hermes_home: str) -> None` (ligne 245) → `None`
- `on_profile_renamed(self, old_name: str, new_name: str, hermes_home: str) -> None` (ligne 250) → `None`
- `read_config_fields(self, hermes_home: str) -> dict[str, Any]` (ligne 256) → `{"values": {}, "placeholders": {}}`
- `write_config_fields(self, values: dict[str, Any], hermes_home: str) -> None` (ligne 262) → lève `NotImplementedError`

### Helpers de module

- `spawn_context_thread(target: Callable[..., Any], *, name: str, daemon: bool = True, args: tuple = (), kwargs: Optional[dict[str, Any]] = None) -> threading.Thread` (ligne 29)
  > Unstarted thread running target under the spawner's contextvars. Every memory-provider background job must go through this. Jamais `threading.Thread` directement.
- `ctx_bound(fn: Callable[..., Any]) -> Callable[..., Any]` (ligne 21)
- `RecallStatus` dataclass (ligne 53): `provider_label: str`, `count: int`, `glyph: str = INDICATOR_GLYPH`
- `is_core_memory_provider(name: Optional[str]) -> bool` (ligne 47)
- `is_trivial_prompt(text: Optional[str]) -> bool` (ligne 75)

## 3. Champs de manifeste reconnus (`PluginManifest`)

Source: `/opt/hermes/hermes_cli/plugins_manifest.py`, `_KNOWN_MANIFEST_FIELDS` (lignes 33-38):

```
name, version, description, author, requires_env, provides_tools, provides_hooks,
kind, hooks, label, optional_env, platforms, external_dependencies,
pip_dependencies, provides_browser_providers, provides_web_providers,
manifest_version, api_version, requires_plugins, python_dependencies,
config_schema, license, homepage, tags, capabilities, emits, listens, hermes,
depends, requires_hermes, python_runtime, provides_locales, requires_auth, oauth,
config_keys
```

- `requires_hermes`: SemVer floor, ex. `">=0.21"`.
- `manifest_version`: 2 recommandé.
- `api_version`: 1.
- `version`: chaîne entre guillemets (ex. `"0.4.0"`).
- `python_dependencies` : `plugins_manifest.py` ne fait que le valider. L'installation est faite par
  le gestionnaire de paquets (`pm/plugin_declarations.py:read_python_declaration`) après consentement
  (`hermes_cli/plugins_cmd_install.py:_install_plugin_python_deps`), au moment où l'activation est admise.
  Un `pyproject.toml` avec une table `[project]` est prioritaire sur le manifeste. S'il contient
  `[build-system]` ou des `optional-dependencies` non vides, le plugin est construit et installé
  comme un package : ce dépôt n'en déclare donc pas.

## 4. Type de plugin

Ce dépôt est un **fournisseur de mémoire** (`register_memory_provider`, classe `MemoryProvider`), PAS un plugin général (`register_tool` / `register_hook` avec `prefetch`, `sync_turn`, etc.).

`prefetch`, `sync_turn`, `on_memory_write`, `on_pre_compress`, `on_session_end` sont des **méthodes de `MemoryProvider`**, pas des hooks.

## 5. Chemin de stockage

Tous les chemins dérivent de `hermes_home` reçu dans `initialize()`. Jamais `~/.hermes`, jamais `/opt/data`, jamais un chemin fourni par le modèle. Le dossier d'index par défaut: `hermes_home / "whoosh-memory" / "index"`.
## 6. Découverte et chargement d'un fournisseur répertoire

Source : `plugins/memory/__init__.py` (dépôt hermes-agent, commit 374a44e1).

- Emplacement : `$HERMES_HOME/plugins/<nom>/`, avec `__init__.py` **à la racine** du dossier.
- `_is_memory_provider_dir` : le texte de ce `__init__.py` doit mentionner `register_memory_provider`
  ou `MemoryProvider` (sinon une analyse AST des `.py` de premier niveau).
- `_load_provider_from_dir` charge le dossier comme un package sous un nom synthétique
  (`<namespace>.<nom>__source_<hash>`) : les imports relatifs fonctionnent, les imports absolus vers
  un sous-dossier du plugin ne fonctionnent pas.
- `register(ctx)` est appelé en premier ; à défaut, la première sous-classe de `MemoryProvider` trouvée.
- Configuration par défaut (`STORAGE_FLAT_JSON`) : `$HERMES_HOME/<nom>/config.json`.
- `backup_paths()` ne concerne que l'état **hors** de `HERMES_HOME` (ici : rien).

## 7. Skills (règles de `agent/skill_utils.py`, hermes-agent 8fcabfdc)

`agent.skill_utils` est un module **interne** : `hermes plugins validate` signale son import (règle 9
du catalogue). `whoosh_memory/skills_index.py` réimplémente donc ses règles à partir de la
configuration, lue par `hermes_cli.config.load_config_readonly()` (API publique) :

- dossiers : `<home>/skills`, puis `skills.create_dir`, puis `skills.external_dirs` (`~` et `${VAR}`
  développés, chemins relatifs à `HERMES_HOME`, dossiers existants, sans doublon ; une liste peut
  être la chaîne `"[...]"` laissée par `hermes config set`) — vérifié identique à
  `get_all_skills_dirs()` ;
- désactivés : `skills.disabled` ∪ `skills.platform_disabled[$HERMES_PLATFORM]`, moins
  `hermes-agent` (jamais désactivable) ;
- exclusions : `EXCLUDED_SKILL_DIRS` (VCS, environnements, caches) et les dossiers de support
  (`references`, `templates`, `assets`, `scripts`) situés sous un `SKILL.md` ;
- frontmatter : YAML sûr (BOM retiré), repli `clé: valeur`.
- Identité d'un skill : `name` du frontmatter, sinon le nom du dossier. Tags et skills liés :
  `metadata.hermes.tags` et `metadata.hermes.related_skills`.
- La liste des skills est déjà dans le prompt système, avec un cache mémoire et
  `.skills_prompt_snapshot.json` (`agent/prompt_builder.py`) : l'index ne l'injecte pas.

## 8. Vision (hermes-agent 374a44e1)

- `PluginContext.register_auxiliary_task(key, *, display_name, description, defaults=None,
  inherit_from=None)` (`hermes_cli/plugins_context.py:709`) : clé alphanumérique et `_`, qui ne doit pas être
  une clé intégrée. `inherit_from="vision"` désigne une tâche du sélecteur (`main_provider_setup._AUX_TASKS`).
  Le collecteur des fournisseurs de mémoire (`plugins/memory/__init__.py:_ProviderCollector`) transmet
  tous les appels `register_*` à un vrai `PluginContext(PluginManifest(name=key=<nom du fournisseur>))`,
  mais lève une erreur pour les autres attributs : `ctx.llm` n'y est **pas** accessible.
- `agent.plugin_llm.PluginLlm(plugin_id=...)` : l'identifiant canonique est `manifest.key or manifest.name`,
  soit `whoosh-memory`. `complete_structured(*, instructions, input, json_schema=None, json_mode=False,
  schema_name=None, task=None, timeout=None, purpose=None, ...)` renvoie un résultat avec `.parsed`. Une image
  se passe sous la forme `PluginLlmImageInput(data=bytes, mime_type=...)`.
- `_check_task` : une tâche enregistrée par le plugin est acceptée. Hériter d'un réglage **intégré**
  demande `plugins.entries.<id>.llm.allow_task_override` (`agent/plugin_llm.py:207`).
- Schéma de configuration (`hermes_cli/web_server_memory.py:_normalize_memory_provider_schema`) :
  - types de champs : `secret`, `select` (`choices`), `boolean`, `integer`, `number`, `text` ;
  - `when` compare **une** valeur sous forme de chaîne (pas de liste) ;
  - `env_var` sur un champ secret, que Hermes lit et écrit dans le `.env`.
- SDK `mcp` 2.3.0 (extra `mcp` de Hermes) :
  - SSE : `mcp.client.sse.sse_client(url, headers=, timeout=, sse_read_timeout=)` ;
  - streamable HTTP : `mcp.client.streamable_http.streamable_http_client(url, http_client=httpx2.AsyncClient)` ;
  - `mcp.ClientSession(read, write)`, puis `initialize()`, puis `call_tool(name, arguments)`.

  Le SDK 1.x propose à la place `streamablehttp_client(url, headers=, timeout=)`.

## 9. Serveurs MCP déclarés dans Hermes (hermes-agent 374a44e1)

- `whoosh_memory/vision/hermes_mcp.py` lit `mcp_servers` par `hermes_cli.config.load_config_readonly()`
  (API publique) et résout `${VAR}` / `${env:VAR}` par l'environnement puis
  `hermes_cli.config.get_env_value` (`.env` du profil, portée de secrets). L'ancienne fonction privée
  `tools/mcp_tool_config.py:_load_mcp_config()` n'existe plus (déplacée dans `tools/mcp/transport.py`).
- Clés lues dans une entrée :
  - `url` : sans `url`, c'est un serveur stdio (`command`, `args`, `env`, `cwd`) : le plugin le lance
    avec `mcp.client.stdio.stdio_client` (environnement minimal du SDK plus `env`) ;
  - `headers` ;
  - `transport` : `"sse"` force SSE ; sinon c'est du streamable HTTP avec repli SSE
    (`tools/mcp_tool_transport.py:639`), comportement reproduit par le plugin ;
  - `auth` : `"oauth"` : jeton géré par le gestionnaire OAuth de Hermes, donc utilisable seulement par
    la connexion de Hermes (ci-dessous) ;
  - `enabled` : vrai par défaut (`tools/mcp_tool_common.py:157`).
- Connexion de Hermes (hermes-agent 59e88db4) : les outils d'un serveur connecté sont enregistrés
  dans `tools.registry.registry` (module de `plugin_api.json`) sous `mcp__<serveur>__<outil>`
  (`tools/mcp/schema.py:mcp_prefixed_tool_name`, caractères hors `[A-Za-z0-9_]` remplacés par `_`).
  Le plugin les appelle par `registry.dispatch(nom, args)`, qui renvoie le JSON de
  `tools/mcp/handlers.py:_render_call_tool_result` (`{"result": …, "structuredContent"?: …}` ou
  `{"error": …}`), et lit leurs paramètres par `registry.get_schema(nom)["parameters"]`. Préférée à
  toute connexion directe quand elle existe dans le processus.

## 10. Tâches cron (hermes-agent 374a44e1)

- `cron/scheduler.py` construit l'agent avec `skip_memory=False` et `platform="cron"` : le fournisseur
  est bien chargé. `agent/agent_init_memory_provider.py:_memory_provider_init_kwargs` transmet alors
  `agent_context="cron"`.
- Les outils d'un fournisseur ne sont proposés que si le toolset `memory` est actif
  (`agent/memory_manager_tools.py:memory_provider_tools_enabled`). Pour une tâche cron, cela passe
  par son `enabled_toolsets`, sinon par `platform_toolsets.cron`.
- Le cron tourne dans le process du gateway, avec sa propre instance de fournisseur. Deux instances
  peuvent donc écrire dans le même index : les écritures de veille attendent le verrou whoosh
  (`writer(timeout=10, delay=0.1)`) au lieu d'échouer.

## 11. Identité, auteurs et skills fournis (hermes-agent 374a44e1)

- `MemoryProvider.on_turn_start(turn_number, message, **kwargs)` reçoit `author_id`, `author_name` et
  `author_is_bot`, c'est-à-dire l'auteur de **ce** tour (`agent/memory_provider.py:178`, appelé depuis
  `agent/turn_context.py:1080`). Une session partagée compte plusieurs participants, et un agent
  du gateway peut être réutilisé d'un tour à l'autre : les droits se recalculent donc à chaque tour.
- `initialize(**kwargs)` peut recevoir `user_id` et `user_id_alt`.
- Plateformes locales observées dans le code : `cli`, `tui`, `desktop`. Celles du gateway : `telegram`,
  `discord`, `slack`, `whatsapp`, `teams`, `api_server`… Plus `cron` et `subagent`.
- `register_skill(name, path, description="")` (`hermes_cli/plugins_content.py:32`) : le nom ne contient
  pas de `:`, et le skill est résolu sous la forme `<plugin>:<nom>` (ici `whoosh-memory:collections`).
  Le collecteur des fournisseurs de mémoire le transmet seulement pour le fournisseur actif
  (`register_skills`).

## 12. Identité de la conversation (hermes-agent 374a44e1)

- `agent/agent_init_params.py:_GATEWAY_IDENTITY_PARAMS` = `user_id`, `user_id_alt`, `user_name`,
  `chat_id`, `chat_name`, `chat_type`, `thread_id`, `gateway_session_key`. Ces valeurs sont transmises à
  `initialize()` quand elles existent (`agent/agent_init_memory_provider.py:145`), avec
  `session_title` quand la session en a un.
- `gateway/session.py:build_session_key` construit la clé
  `<ns>:<plateforme>:<chat_type>[:<scope slack>][:<chat_id>][:<thread_id>][:<user>]`. Elle est stable par
  conversation, et le plugin s'en sert comme `scope` (repli : `plateforme:chat_id:thread_id`, sinon
  `plateforme:session_id`). Une conversation privée a `chat_type == "dm"`.
- `sync_turn(..., turn_author={"id", "name", "is_bot"})` donne l'auteur du côté utilisateur. Le gestionnaire
  ne le transmet qu'aux signatures qui l'acceptent.
- whoosh-ng : `writer.add_field(name, type)` ajoute un champ à un index existant, ce qui sert à la
  migration v0.9. Le paramètre `filter=` de `searcher.search` restreint les résultats sans modifier les scores.

## 13. Collections de photos (whoosh-ng)

- `whoosh_modern.schema_discovery.SchemaDiscovery.from_sample(documents, sample_size=5)` : types
  déduits des valeurs (liste → `KEYWORD`, nombre → `NUMERIC`, texte → `TEXT`), champs non stockés.
  Les options `overrides` / `exclude` et les options de champ `stored`, `text_analyzer`,
  `keyword_options` n'existent qu'à partir de whoosh-ng 5.5 (PR dorel14/whoosh-ng#464) : le plugin
  essaie la signature complète, puis l'ancienne, puis construit le schéma lui-même.
- En 5.4.0, `import whoosh_modern` charge `numpy` (fournisseur hnswlib) : sans numpy, le plugin passe
  directement au schéma construit à la main.
- `writer.add_field(name, field)` ajoute un champ à un index existant (ajout de champ d'un schéma de
  photos) ; `update_document` remplace la fiche selon le champ `unique` `doc_id`.

## 14. Onglet de l'ancien dashboard (hermes-agent 374a44e1, déprécié : voir § 18)

- Découverte : `<plugin>/dashboard/manifest.json` (`hermes_cli/web_server_dashboard.py:_dashboard_plugin_entry`) :
  `name`, `label`, `icon` (nom Lucide, ex. `Database`), `tab.path`, `tab.position` (`after:skills`),
  `entry` (bundle JS IIFE), `api` (fichier Python relatif au dossier `dashboard/`). Le `name` doit être
  celui du plugin, sinon l'onglet n'est pas enregistré.
- Servi seulement si le plugin est activé pour le profil (`plugins.enabled`).
- `api` : un `router` FastAPI monté sous `/api/plugins/<name>/`, derrière l'authentification du dashboard ;
  le fichier est importé seul (`plugin_isolation.import_user_code`), d'où le chargement explicite du
  sous-package `whoosh_memory` dans `dashboard/plugin_api.py`. Profil de la requête :
  `hermes_constants.get_hermes_home()`. Une route `def` s'exécute hors de la boucle d'évènements.
- SDK côté navigateur : `window.__HERMES_PLUGIN_SDK__` (`React`, `hooks`, `components`, `fetchJSON`,
  `authedFetch`) et `window.__HERMES_PLUGINS__.register(name, Component)`.

## 15. Économie de tokens (hermes-agent 8fcabfdc)

- `MemoryManager.add_provider` lit `get_tool_schemas()` **avant** `initialize()` pour construire la
  table de routage (`agent/memory_manager.py`), puis `inject_memory_provider_tools` relit
  `get_all_tool_schemas()` **après** (`agent/memory_manager_tools.py`). Le plugin déclare donc tous ses
  outils avant `initialize()` et ne montre au modèle, après, que ceux du contexte : la table de routage
  reste un sur-ensemble.
- Les outils d'un fournisseur de mémoire ne sont pas dans `tools.registry` : la recherche d'outils
  (`tools/deferral.py:is_deferrable_tool_name`, toolset `None` → jamais différé) ne les cache pas, et
  `execute_code` (`SANDBOX_ALLOWED_TOOLS` : 7 outils intégrés) ne les atteint pas.
- Plugin codemode (junbo-hh/hermes-codemode 461136d) : expose `mcp__*` et `extra_tools` du registre,
  appelés par `ctx.dispatch_tool` → `registry.dispatch`, qui ne vérifie pas l'activation du toolset.
- Un fournisseur de mémoire peut enregistrer des outils de registre (`plugins/memory/__init__.py`,
  `register_tool` relayé avec un gestionnaire lié au profil). `default_platforms` (plateformes où le
  toolset est actif tant que l'utilisateur n'a rien choisi) nomme ici une plateforme fictive
  (`codemode`) : toolset éteint partout par défaut.

## 16. Surfaces publiques (`hermes plugins validate`)

- La liste des imports autorisés est `hermes_cli/data/plugin_api.json`
  (doc : `website/docs/developer-guide/plugins/public-api.md`) ; tout autre module de Hermes donne
  un avertissement « private core imports », motif de refus au catalogue (règle 9).
- Le plugin n'importe que `hermes_constants`, `hermes_cli.plugin_events` (`broadcast_plugin_event`,
  § 18), `hermes_cli.config` (lecture, `get_env_value`,
  `save_config(..., merge_existing=True)` et `is_managed()` pour l'ajout des outils à codemode),
  `agent.memory_provider` et `agent.plugin_llm`. Validation locale : `hermes plugins validate <dossier du
  plugin>` → 0 avertissement.

## 17. Réglages dans l'onglet du plugin

- `get_config_schema()` renvoie `[]` (permis : « [] if none ») : Configuration › Mémoire et
  `hermes memory setup` ne montrent aucun réglage, `hermes memory setup` sert seulement à activer le
  plugin. Tous les réglages sont servis par `grouped_settings_schema()` aux onglets Réglages et Vision
  de la page (`GET /api/plugins/whoosh-memory/settings?view=all`, `PUT …/settings`).
- Les valeurs simples passent par `WhooshMemoryProvider.save_config` (même `config.json`). Les secrets
  (`secret: true`) passent par `hermes_cli.config.save_env_value` / `remove_env_value` (module autorisé
  par `plugin_api.json`) : ils vont dans le `.env` du profil, jamais dans `config.json`, et l'API ne
  renvoie que leur présence (booléen).
- Les réglages de veille (`half_life_days`, `max_age_days`, `prefetch*`) sont stockés dans l'entrée
  de chaque collection de veille (`collections.json`), plus dans `config.json`.

## 18. Webapp et Hermes Desktop (hermes-agent d370fe4f)

- `hermes dashboard` est déprécié (`hermes_cli/subcommands/dashboard.py:DASHBOARD_DEPRECATION`) : le
  Webapp du gateway (`hermes webapp`) et Hermes Desktop le remplacent, et la surface
  `window.__HERMES_PLUGIN_SDK__` « va être retirée »
  (`website/docs/user-guide/features/extending-the-dashboard.md`). Le plugin garde `dashboard/dist/index.js`
  tant que le dashboard existe.
- Interface du Webapp / Desktop : `desktop/plugin.js` dans le paquet du plugin
  (`website/docs/developer-guide/desktop-plugin-sdk.md`, « One package, both SDKs »). Module ESM chargé
  sans build ; imports limités à `@hermes/plugin-sdk`, `react`, `react/jsx-runtime` (refusés sinon au
  chargement et par le contrôle `desktop surface` de `hermes plugins validate`,
  `hermes_cli/plugin_validate_desktop.py`). Hermes copie ce fichier dans
  `$HERMES_HOME/desktop-plugins/<id>/` de la machine qui sert le Webapp, même sans Desktop. La partie
  interface est désactivée par défaut (Capacités › Plugins).
- Contributions utilisées : `ROUTES_AREA` (`/whoosh-memory`), `SIDEBAR_NAV_AREA` (codicon `database`),
  pas de `ctx.registerSettingsPage` : les réglages sont dans les onglets de la page. Les
  données passent par `ctx.rest(path, {method, body})` → `/api/plugins/whoosh-memory/<path>` avec le
  profil de l'agent actif (`?profile=`), et `ctx.onEvent`. `ctx.rest` ne renvoie que du JSON : aperçus
  d'images par `GET /thumb.json` (`data:` URL).
- Le backend `dashboard/plugin_api.py` est le même : le gateway le monte sous `/api/plugins/<name>/`
  (`hermes_cli/web_server_dashboard.py`) seulement si le plugin est dans `plugins.enabled`, et rattache
  chaque requête au profil par une variable de contexte (`_plugin_route_secret_scope`,
  `hermes_constants.get_hermes_home_override`). Un thread ne l'hérite pas : les scans lancés depuis la
  page tournent sous `contextvars.copy_context().run`. Avec `plugins.isolation: host`, le routeur tourne
  dans l'hôte de plugins du profil (réponses mises en tampon).
- Évènements : `hermes_cli.plugin_events.broadcast_plugin_event("whoosh-memory", "progress", {...})`
  (module de `hermes_cli/data/plugin_api.json`) → `plugin.whoosh-memory.progress` pour les clients
  connectés au processus qui l'émet ; ailleurs (cron, CLI) l'appel ne fait rien. La page garde un relevé
  de `/status` en secours.
- Langue : `useI18n().locale` (langue d'affichage de Hermes, `display.language`) ; la page envoie
  `lang=` à chaque appel `ctx.rest`, et le serveur traduit libellés et messages
  (`whoosh_memory/i18n.py`). `ctx.i18n.register` n'est pas utilisé : il résout des clés par chemin
  pointé (`panel.title`), incompatible avec des clés en texte français. Champs du SDK : `Input`,
  `Textarea`, `Select*` (Radix : pas de valeur vide, d'où une valeur sentinelle), `Switch`, `ListRow`
  (ligne de réglage native).
- Styles : variables du thème (`--ui-text-*`, `--ui-stroke-secondary`, `--ui-bg-card`, `--ui-bg-elevated`,
  `--ui-accent`, `--ui-red`, `--ui-green`) en styles en ligne ; composants `Button` et `Badge` du SDK.

## 19. Règles d'affichage des skills (hermes-agent 59e88db4)

- `agent/skill_utils.py` : `get_disabled_skill_names(platform)` = `skills.disabled` ∪
  `skills.platform_disabled.<platform>` (plateforme de la session, sinon `HERMES_PLATFORM` /
  `HERMES_SESSION_PLATFORM`) ; `skill_matches_platform` compare `platforms:` à `sys.platform`
  (`macos`→`darwin`, `windows`→`win32`) ; `extract_skill_conditions` lit `metadata.hermes`
  (`requires_toolsets`, `requires_tools`, `fallback_for_toolsets`, `fallback_for_tools`,
  `session_platforms`).
- `agent/prompt_builder.py:_skill_should_show` : `session_platforms` masque un skill hors de ces
  canaux (plateforme inconnue : affiché) ; `requires_*` le masque s'il manque un outil,
  `fallback_for_*` s'il est présent.
- Le fournisseur de mémoire reçoit `platform` à `initialize()` mais pas les toolsets de l'agent :
  le plugin applique désactivation, système et canal, et signale les conditions d'outils
  (`conditions` dans les résultats de `whoosh_skill_search`). Les règles sont gardées dans le
  manifeste de l'index (`visibility`), relu une fois s'il vient d'une version antérieure.

## 20. Racine partagée entre profils (modèles de schéma, sur option)

- `hermes_constants.get_default_hermes_root(home=...)` : racine de l'installation pour un dossier de
  profil (`<racine>/profiles/<nom>` → `<racine>`). Utilisée **seulement si `templates_shared` est
  actif** : les modèles partagés y sont rangés (`<racine>/whoosh-memory/shared-templates.json`).
  Par défaut, les modèles enregistrés restent dans le dossier du profil actif
  (`<profil>/whoosh-memory/templates.json`). Import à la demande ; si l'import échoue, repli sur le
  dossier du profil.

## 21. Skills du projet (hermes-agent e84079c3)

- `agent/skill_utils.py` : `get_skill_search_roots()` place en tête les dossiers de skills du projet
  (`get_project_skills_dirs`) : `.hermes/skills` et `.agents/skills` (`PROJECT_SKILLS_SUBDIRS`) de la
  racine du projet, hors dossier de skills du profil. Racine : `find_project_root()`, ancêtre le plus
  proche qui contient `.git` (le dossier personnel n'en est pas une), à partir de
  `agent.runtime_cwd.resolve_agent_cwd()`. Chargée seulement si `skills.project_discovery` n'est pas
  `false` et si la racine est dans `skills.trusted_project_dirs` (`is_project_root_trusted`).
- Dossier de travail côté plugin : `cwd` passé à `initialize()` quand Hermes le fournit, sinon
  `agent.runtime_cwd.resolve_agent_cwd()`, que `developer-guide/memory-provider-plugin.md`
  recommande aux fournisseurs de mémoire (« If `cwd` is absent and directory routing is needed »).
  Les règles de `skill_utils` (module interne) sont réimplémentées dans `skills_index.py`, comme le
  reste du scan des skills.


## 22. Secrets et variables du backend vision : portée du profil, sans repli

Revue du catalogue Hermes. Module : `whoosh_memory/hermes_config.py`.

- Jeton de vision (`WHOOSH_MEMORY_VISION_TOKEN`) : `agent.secret_scope.get_secret`. Interpolation
  `${VAR}` / `${env:VAR}` des serveurs MCP : `get_secret`, puis `hermes_cli.config.get_env_value`
  (`.env` du profil, lui aussi limité à la portée, hermes-agent #67027).
- **Une erreur de portée vaut « indisponible »**. Exemple : `UnscopedSecretError` levée sous
  multiplexage sans portée active. Dans ce cas, le jeton est vide et `${VAR}` reste non résolu ;
  le serveur MCP échoue alors à l'authentification, sans recevoir la valeur d'un autre profil.
  Aucune erreur de Hermes ne mène à `os.environ`.
- Même règle pour la configuration (`load_config_readonly`) et le dossier du profil
  (`hermes_constants.get_hermes_home`). Une erreur donne une configuration vide, sans relire le
  `config.yaml` du `HERMES_HOME` du lancement.
- L'environnement du processus n'est lu que hors de Hermes (`ImportError` : tests, outil autonome).

## 23. Notes en cours de travail : hook `transform_tool_result`

Module : `whoosh_memory/notes.py`.

- `register(ctx)` appelle `ctx.register_hook("transform_tool_result", …)`. Le contexte des plugins
  de mémoire le permet (`plugins/memory/__init__.py`, `register_hook` → `_register_fallback_hook`,
  remplacé à chaque rechargement du plugin). Une version de Hermes sans cette méthode : les notes
  sont simplement indisponibles.
- Le hook est global au processus. Il reçoit `tool_name`, `args`, `result`, `session_id`,
  `status`, `error_message` (`tools/calls.py`, `_apply_transform_tool_result_hook`). Le plugin
  retrouve la session par `session_id` (registre `notes._ACTIVE`, rempli à `initialize` et à
  `on_session_switch`, vidé à `shutdown`). Sans session connue : `None` (résultat inchangé).
- Il renvoie le résultat suivi des notes (premier `str` renvoyé par un hook gagne), ou `None`.
- Les actions des outils `whoosh_*` ne déclenchent pas de contrôle.
- Les verdicts sont lus dans `assistant_content` de `sync_turn`.

## 22 bis. Fichiers protégés par Hermes : `agent.file_safety`

Revue du catalogue (2026-12-23). Une collection peut couvrir n'importe quel dossier du home de Hermes.

- Chaque fichier candidat d'une collection (fichiers, fiches, photos) passe par
  `agent.file_safety.get_read_block_error(chemin réel)` : identifiants du home, des profils et de
  la racine (`auth.json`, `mcp-tokens/`, `webhook_subscriptions.json`, `browser-profile/`,
  `vault/`, `webapp/`…), `.env`, fichiers système. Un fichier bloqué n'est pas indexé ; s'il
  l'était, il est retiré au passage suivant.
- Même contrôle pour le chemin d'une collection (`_check_path`, création et modification) et pour
  les images servies par le dashboard (vignettes, test de description).
- Si la vérification lève une erreur, le fichier est considéré comme bloqué. Hors de Hermes
  (module absent), seuls les motifs `SENSITIVE_PATTERNS` du plugin s'appliquent.
- `collections_manager_contexts` vaut désormais `cron` par défaut : un agent délégué ne gère les
  collections que si l'utilisateur ajoute `subagent`.

## 24. Faits tirés des conversations : `PluginLlm` et tâche auxiliaire (hermes-agent 7cc97ea7)

- **Modèle** : `agent.plugin_llm.PluginLlm(plugin_id="whoosh-memory").complete_structured(
  instructions=…, input=[PluginLlmTextInput(text=…)], json_schema=…, schema_name="memory_facts",
  task="whoosh_memory_facts", timeout=120, purpose=…)`. C'est l'API des plugins, avec les
  contrôles de confiance de Hermes (`plugins.entries.whoosh-memory.llm.*`). La réponse est lue
  dans `result.parsed`, sinon dans le texte.
- **Tâche** : `ctx.register_auxiliary_task("whoosh_memory_facts", display_name=…,
  description=…)` dans `register(ctx)`. Le contexte des plugins de mémoire transmet tout
  `register_*` à un vrai `PluginContext` (`plugins/memory/__init__.py`, `__getattr__`). Le
  modèle se règle dans `auxiliary.whoosh_memory_facts` de config.yaml, sinon le modèle
  auxiliaire par défaut.
- **Quand** :
  - `on_session_end` ;
  - `on_session_switch`, pour la conversation quittée ;
  - au démarrage, pour les conversations restées en attente (5 au plus).

  L'appel se fait dans le thread d'écriture du plugin, sans tenir le verrou de l'index, et jamais
  pendant un tour. Contextes secondaires (`cron`, `subagent`, `flush`) : rien, comme pour les
  écritures.
- **Entrée** : les tours indexés de la conversation, déjà caviardés par Hermes avant
  `sync_turn` (`_redact_for_provider`). Les secrets restants sont masqués dans le texte des faits
  (`redact_secrets`).
