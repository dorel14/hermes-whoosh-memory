# whoosh-memory — mémoire locale pour Hermes Agent

Fournisseur de mémoire (`MemoryProvider`) pour [Hermes Agent](https://github.com/NousResearch/hermes-agent),
basé sur [whoosh-ng](https://github.com/dorel14/whoosh-ng). Il indexe localement :

- chaque tour de conversation (`sync_turn`) ;
- les écritures de la mémoire intégrée, MEMORY.md et USER.md (`on_memory_write`, avec ajout, remplacement et suppression).
  Au démarrage, les entrées déjà présentes dans ces fichiers (écrites avant le plugin ou à la main) sont rattrapées.
  Une entrée retirée de MEMORY.md / USER.md (condensation, remplacement) reste dans l'index comme archive,
  avec un poids réduit au rappel ; seul `whoosh_forget` l'efface (réglages `builtin_memory_sync`, `memory_archive`,
  `memory_archive_weight`). La page du plugin détaille l'index (entrées actives, archives, conversations, notes,
  taille sur le disque) et l'état des deux fichiers face aux plafonds de Hermes ;
- les notes que l'agent enregistre explicitement (outil `whoosh_add`).

Avant chaque tour, il injecte les souvenirs pertinents (`prefetch`). Par défaut, tout reste local, sans
appel réseau (voir « Transparence » pour les options qui en font).

## Disclosure / Transparence

**English summary.** Local memory provider for Hermes Agent built on whoosh-ng: it indexes conversation
turns, `MEMORY.md` / `USER.md` writes and agent notes, plus optional indexes for skills, saved web
research ("veille"), folders of files and photo folders described by a vision model, with a page in the Hermes Webapp / Desktop (and the legacy dashboard).
The web UI and the settings follow Hermes' language (French or English; English for any other
language). Tool descriptions, the system prompt block and the bundled agent skills are in English;
the agent still answers in the user's language.

| What | When | Details |
|---|---|---|
| Network calls | only if configured (off by default) | vision backend `mcp` (a server declared in Hermes, images sent to it), `openai` (OpenAI-compatible API, images sent to it) or `hermes` (Hermes' own vision model); optional embedding providers (`ollama` host, model downloads by `fastembed` / `sentence-transformers`) |
| Reads outside its own data | always / on admin request | conversation turns and Hermes memory writes it receives; skill directories (`skills/`, `skills.create_dir`, `skills.external_dirs`); Hermes `config.yaml` (`skills`, `mcp_servers`, `plugins`); folders an admin or authorised agent adds to a collection, limited to `HERMES_HOME` and `collections_allowed_roots` (sensitive files such as `.env`, keys and `auth.json` are never indexed) |
| Writes outside its own data | only when the codemode plugin is enabled | adds its four search tools to `plugins.entries.codemode.settings.extra_tools` in the profile `config.yaml` through `hermes_cli.config.save_config` (existing entries kept; `codemode_integration = off` disables it) |
| Own data | always | `<HERMES_HOME>/whoosh-memory/` (indexes, settings, description cache, progress files) |
| Background work | always | one writer thread per session; photo description and collection scans run on background threads (session or the plugin's web page) |
| Credentials | only for the vision backend | one optional secret (`WHOOSH_MEMORY_VISION_TOKEN`), stored by Hermes in the profile `.env` through the `secret` config field and read with `agent.secret_scope.get_secret`; `${VAR}` in MCP headers are resolved through Hermes |
| Shell commands | never in the plugin | the optional standalone CLI (`whoosh_memory/cli.py`, not used by Hermes) can run `tesseract` for OCR |
| Telemetry | never | — |

**Résumé.** Rien ne sort de la machine tant qu'aucun backend vision ni fournisseur d'embeddings distant
n'est configuré. Le plugin lit les tours de conversation, les dossiers de skills, la configuration de
Hermes et les dossiers ajoutés aux collections (limités à `HERMES_HOME` et `collections_allowed_roots`) ;
il écrit dans `<HERMES_HOME>/whoosh-memory/` et, si codemode est activé, ajoute ses outils à
`extra_tools` de codemode. Aucune télémétrie.

## Installation

```bash
hermes plugins install dorel14/hermes-whoosh-memory --enable
```

Hermes installe le plugin dans `$HERMES_HOME/plugins/whoosh-memory/`, puis demande l'accord pour
installer ses dépendances Python, déclarées dans `pyproject.toml`. En mode non interactif, ajoute
`--yes-deps`.

| Dépendance | Pour quoi | Installée |
|---|---|---|
| `whoosh-ng[vector]>=8.0.4,<9` | moteur de recherche ; numpy (extra `vector`) pour la recherche par le sens | partout |
| `whoosh-ng[vector,libembedding]` | libembedding-ng (extra `libembedding`) : embeddings locaux | Linux x86_64 / aarch64, Windows x64, macOS 14+ Apple Silicon |
| `Pillow>=10,<14` | vignettes et réduction des images (besoin propre au plugin) | partout (déjà figé par Hermes) |

Les dépendances de whoosh-ng passent toutes par ses extras : leurs bornes restent celles que
whoosh-ng déclare.

**Ne rien installer avec `pip`.** Hermes (son gestionnaire de paquets, PM) installe ces
dépendances dans son propre environnement, sous ses versions figées, et les réinstalle à chaque
`hermes update`. Ce qui est ajouté à la main avec `pip` disparaît à la mise à jour suivante. Si
une dépendance manque :

- `hermes pm status` dit pourquoi (conflit avec une version figée de Hermes, accord refusé) ;
- `hermes plugins disable whoosh-memory` puis `hermes plugins enable whoosh-memory`, en
  acceptant les dépendances, relance l'installation ;
- `hermes pm repair` reconstruit un environnement abîmé ;
- puis redémarrer Hermes.

Chaque version du plugin est vérifiée en CI contre le `uv.lock` de Hermes
(`scripts/check_hermes_pins.py`) : bornes hautes partout, et aucune contrainte qui exclut une
version figée par Hermes.

Active-le ensuite comme fournisseur de mémoire (un seul fournisseur externe peut être actif à la fois) :

```yaml
# $HERMES_HOME/config.yaml
memory:
  provider: whoosh-memory
```

puis `hermes memory setup` pour activer le plugin. Les options se règlent dans les onglets
**Réglages** et **Vision** de la page Whoosh Memory.

## Outils exposés à l'agent

| Outil | Rôle |
|-------|------|
| `whoosh_search(query, limit=5, platform?, author?, since?, until?, this_chat?)` | Recherche plein texte (BM25) dans les souvenirs, filtrable par plateforme, auteur, date et conversation |
| `whoosh_open(id \| path, offset, max_chars)` | Lit un document, page par page |
| `whoosh_add(content, title?)` | Enregistre une note (l'id est généré) |
| `whoosh_forget(id \| path)` | Supprime un document |
| `whoosh_skill_search(query, limit=5, category?)` | Trouve le skill **et la section** pertinents (procédures, commandes, fichiers annexes) |
| `whoosh_reindex(target="skills", full=false)` | Réindexe les skills à la demande |
| `whoosh_collections(action=list\|create\|update\|index\|drop, …)` | Gère les collections (index dédiés créés à la demande) |
| `whoosh_collection_add(collection, title, content, tags?, path?)` | Dépose un contenu produit par l'agent dans une collection |
| `whoosh_collection_search(query, collections?, tags?, limit?)` | Cherche dans une ou plusieurs collections |
| `whoosh_veille_add(url, title, summary, key_points?, topics?, published_at?, collection?)` | Enregistre une source dans une collection de veille (une URL = une fiche, mise à jour si déjà connue) |
| `whoosh_veille_search(query?, topics?, since_days?, limit?, collections?)` | Cherche dans les collections de veille, les sources récentes en premier ; sans `query`, les plus récentes |
| `whoosh_vision_mcp_list(server?)` | Serveurs MCP déclarés dans Hermes ; avec `server`, ses outils et leurs paramètres |
| `whoosh_vision_test(path)` | Décrit une image avec le backend vision configuré (pour valider la configuration) |
| `whoosh_stats()` | Nombre de documents par type, état de l'index des skills |

Chaque outil renvoie du JSON, y compris en cas d'erreur (`{"error": "..."}`).

## Métadonnées et confidentialité des souvenirs

Chaque souvenir garde **d'où il vient et qui l'a écrit** : plateforme (`telegram`, `cli`…), conversation
(`chat_id`, nom du groupe, fil), auteur (identifiant et nom, relus à chaque tour), utilisateur et date.
Ces informations viennent de Hermes : `initialize` reçoit `chat_id`, `chat_name`, `chat_type`, `thread_id`,
`user_id`, `user_name` et `gateway_session_key`, et `sync_turn` reçoit `turn_author`.

- On peut alors chercher, par exemple, « ce qu'on s'est dit sur Telegram la semaine dernière »
  (`platform="telegram"`, `since=…`) ou « ce que Paul a demandé » (`author="paul"`).
- Les résultats et le rappel automatique affichent la date, la conversation et l'auteur. Un auteur
  sans nom est montré sous la forme `user_<empreinte>`, comme Hermes avec `privacy.redact_pii`,
  jamais par son identifiant brut. `author=` accepte le nom, l'identifiant ou cette empreinte
  (retrouvée en hachant les identifiants de l'index, SHA-256 comme Hermes) ; la règle de
  visibilité s'applique toujours par-dessus.
- Les index créés avant la v0.9 sont migrés à l'ouverture : les champs manquants sont ajoutés, les
  anciens souvenirs sont conservés et restent visibles des admins.

Règles de visibilité (`recall_scope = auto`, par défaut), appliquées au rappel automatique comme aux
outils `whoosh_search`, `whoosh_open` et `whoosh_forget` :

| Contexte | Souvenirs visibles |
|---|---|
| Conversation partagée (groupe, canal, fil) | Uniquement ceux de **cette** conversation, même pour un admin : tout le groupe lit la réponse |
| Conversation privée ou session locale d'un admin | Tous |
| Conversation privée d'un autre utilisateur | Ses propres échanges, et ce qui a été dit dans cette conversation |

Pour retrouver depuis Telegram ce qui a été dit en CLI, mets ton identifiant Telegram dans
`admin_user_ids`. `recall_scope = all` désactive ces règles (comportement d'avant la v0.9).

## Index des skills

Un index dédié (`$HERMES_HOME/whoosh-memory/skills/`) découpe chaque skill en documents :
un résumé (nom, description, tags), une entrée par section `##` / `###` de `SKILL.md`, et une
par section des fichiers annexes (`references/*.md`…). La recherche pondère le nom, la description
et les tags, puis les titres de section, puis le texte, et renvoie un résultat par skill.

- **Un index par agent** : chaque profil a le sien, construit à partir de ses répertoires de skills
  (`skills/` du profil, `skills.create_dir`, `skills.external_dirs`).
- **Skills du dossier de travail** (`skills_project_dirs`, activé par défaut), comme Hermes : quand le
  dossier de travail de la conversation est dans un dépôt git listé dans `skills.trusted_project_dirs`
  (et que `skills.project_discovery` n'est pas désactivé), ses skills (`.hermes/skills`,
  `.agents/skills`) sont cherchés aussi, dans un index à part par projet
  (`whoosh-memory/skills-projects/`). Les résultats portent `source` (`project` | `profile`) ; un
  skill du projet masque celui du profil qui porte le même nom. Un projet non approuvé est ignoré.
- **Mêmes règles que la liste de skills de Hermes** pour l'agent et le canal de la conversation : la
  recherche écarte les skills désactivés (`skills.disabled`, et `skills.platform_disabled.<canal>`
  pour le canal en cours), ceux faits pour un autre système (`platforms:`) et ceux réservés à
  d'autres canaux (`metadata.hermes.session_platforms`). Les conditions d'outils
  (`requires_toolsets`, `requires_tools`, `fallback_for_*`) sont signalées dans le résultat
  (`conditions`) plutôt qu'appliquées : Hermes ne transmet pas au plugin les toolsets activés pour
  l'agent, que l'agent connaît. Un index d'une version antérieure est relu une fois au scan suivant.
- L'index est mis à jour en incrémental, sans redémarrage : au début de chaque conversation, avant
  une recherche (au plus toutes les 5 s), à l'ouverture de la page Whoosh Memory (au plus une fois par
  minute) et avec ses boutons **Mettre à jour les skills** et **Reconstruire**. Le chargement du
  plugin par la passerelle ne lance rien : avant la première conversation ou la première ouverture de
  la page, l'index n'existe pas encore.
- Ces résultats ne sont jamais injectés automatiquement : Hermes a déjà la liste des skills dans son
  prompt, et l'outil sert à trouver le bon skill et la bonne section, à charger ensuite avec `skill_view`.

## Collections (index créés à la demande)

Un admin, ou un agent à qui l'on a donné les outils du plugin, peut créer à tout moment un index
dédié à un contenu précis, par exemple « indexe les contrats du dossier /opt/data/docs/acme » :

```
whoosh_collections(action="create", name="acme",
                   description="Contrats et comptes rendus du client ACME",
                   paths=["/opt/data/docs/acme"], extensions=[".pdf", ".docx", ".md"],
                   exclude=["archives/*"])
```

- **Le contenu.** Une collection indexe des fichiers (PDF, DOCX, Markdown, texte, code) et des notes
  déposées par l'agent (`whoosh_collection_add`) ; une collection de fiches (`kind="records"`) ne
  contient que des entrées déposées par l'agent, selon ses champs (voir plus bas). L'indexation est incrémentale : seuls les fichiers
  nouveaux ou modifiés sont retraités, et les fichiers supprimés sont retirés.
- **La description** est montrée à l'agent dans son prompt : c'est elle qui lui dit où chercher.
- **Les chemins sont limités** à `HERMES_HOME` et aux racines de `collections_allowed_roots` (symlinks
  résolus). Les fichiers sensibles (`.env`, clés, `auth.json`, `credentials*`…) ne sont jamais indexés.
- **Options d'une collection** : `recall` la fait remonter automatiquement avant chaque tour, dans un
  bloc à part ; `private` la rend visible des seuls admins et agents autorisés.
- **Le skill fourni** `whoosh-memory:collections` explique à l'agent la procédure complète (voir « Skills fournis »).

| Qui | Peut |
|---|---|
| Admin : session locale (`admin_platforms`, par défaut `cli,tui,desktop`) ou utilisateur listé dans `admin_user_ids` (ex. ton ID Telegram) | Tout, y compris supprimer une collection (`drop`, avec `confirm` égal au nom) |
| Agent autorisé : contexte listé dans `collections_manager_contexts` (par défaut `cron` ; ajouter `subagent` pour les agents délégués) | Créer, modifier, indexer, ajouter du contenu |
| Tout autre utilisateur | Chercher dans les collections non privées |

Dans une session partagée (un groupe Telegram), l'auteur est relu à **chaque tour** (`on_turn_start`) :
un message d'un non-admin n'hérite pas des droits de l'admin qui a parlé juste avant.

### Collections de photos (champs au choix)

Une collection créée avec `photo_schema` indexe des images : le backend vision (voir plus bas) décrit
chaque photo **selon les champs que tu as choisis**, puis la fiche est indexée. Le plus simple est de
donner une fiche d'exemple :

```
whoosh_collections(action="create", name="vacances", description="Photos de vacances",
                   paths=["/opt/data/photos/vacances"],
                   photo_schema={"filename": "vacances_001.jpg",
                                 "contexte": "cabine / extérieur / lit / etc.",
                                 "tenue": "description de la tenue",
                                 "niveau": "soft / suggestif / sensuel / nsfw",
                                 "pose": "...", "details": "...",
                                 "mots_cles": ["hiver", "selfie"],
                                 "description_courte": "..."})
```

| Valeur d'exemple | Type déduit | Indexé comme | Filtre `where` |
|---|---|---|---|
| `"a / b / c"` (sans « etc. ») | `choice` | valeur exacte | une valeur ou une liste (l'une d'elles) |
| liste | `keywords` | mots-clés sans accents | un mot ou une liste (tous présents) |
| nombre | `number` | nombre | valeur ou `{"min": , "max": }` |
| tout autre texte | `text` (le texte sert d'indication au modèle) | plein texte sans accents | mots cherchés dans le champ |

La forme explicite `{"niveau": {"type": "choice", "values": [...], "description": "..."}}` est aussi
acceptée. `filename` et `path` sont remplis par le plugin.

- **Description par lots.** `action="index"` décrit au plus `limit` images (réglage `photos_batch_size`,
  200 par défaut) ; le reste est compté `pending` et traité au passage suivant. En session principale le
  lot tourne sur un fil dédié (suivi avec `action="list"`) ; une tâche cron le fait directement.
- **Cache.** Les descriptions sont gardées par empreinte sha256 : une photo renommée ou déplacée n'est pas
  renvoyée au modèle. Changer de champs (`action="update"`, `photo_schema=...`) relance les descriptions ;
  ajouter un champ est possible, changer son type est refusé.
- **Recherche.** `whoosh_collection_search(where={"niveau": "sensuel", "mots_cles": ["hiver"]})`
  (`query` facultatif) renvoie le chemin et les valeurs des champs. Les collections de photos ne
  sont jamais injectées avant les tours.
- Un outil MCP sans paramètre de consigne (`vision_mcp_prompt_arg` vide) renvoie une légende libre : elle
  va dans le champ texte dont le nom contient « description » et les autres champs restent vides.
- **Schéma de réponse transmis au modèle.** En plus de la consigne (qui décrit toujours les champs), le
  JSON Schema des champs est envoyé quand le backend sait l'utiliser :
  - `hermes` : sortie structurée (`complete_structured`) ;
  - `mcp` : argument `vision_mcp_schema_arg` de l'outil ; vide, il est détecté parmi `schema`,
    `json_schema`, `response_schema`, `output_schema`, `format_schema` ; `none` le désactive. Passé
    en objet, ou en texte JSON si l'outil déclare ce paramètre en `string`. Si l'outil demande
    aussi un mode JSON, le mettre dans `vision_mcp_extra_args` (ex. `{"format": "json"}`) ;
  - `openai` : `response_format` de type `json_schema` (sortie contrainte d'Ollama, vLLM, LM
    Studio…) ; si le serveur le refuse (HTTP 400 ou 422), repli sur `json_object`.
  Le schéma n'est pas envoyé en mode `replace` avec une consigne de collection (réponse libre).
- **Consigne de la collection** (`prompt`) : contexte ou style donné au modèle (« photos de famille,
  décris en français »). `prompt_mode="complete"` (défaut) la place avant les consignes des champs ;
  `"replace"` l'envoie seule, pour un petit modèle comme moondream qui répond en texte libre.
  `{champs}` est remplacé par la liste des champs. Changer la consigne relance les descriptions.
- **Outil MCP de la collection** (`vision_tool`) : remplace pour cette collection l'outil des
  réglages (`vision_mcp_tool`), sur le même serveur. Son argument image est redétecté
  (`video_base64`…) au lieu de reprendre `vision_mcp_image_arg`. Changer d'outil relance les
  descriptions. Ignoré si le modèle de vision n'est pas un serveur MCP.
- **Vidéos** (`media="videos"`) : GIF animés et courtes vidéos (`gif mp4 webm mov mkv m4v` par
  défaut), envoyés tels quels à l'outil MCP, qui en extrait des images (ex.
  `analyze_animation_json`). Serveur MCP obligatoire ; au-delà de `photos_video_max_mb` (9 Mo par
  défaut), la vidéo est écartée. Pas d'aperçu des vidéos dans le tableau de bord (GIF : première
  image).
- Le schéma de l'index est déduit avec `SchemaDiscovery` de whoosh-ng quand il est disponible (options de
  champ natives à partir de whoosh-ng 5.5), sinon construit directement.

### Synonymes dans les recherches (expansion de requête)

Réglage `query_expansion` (page Mémoire de Hermes) : `synonyms` (défaut), `synonyms+prf`, `off`.

- Une recherche trouve aussi les **synonymes** des mots de la requête, avec un poids de 0,5 : un mot
  d'origine passe toujours avant un synonyme. Les outils renvoient `expanded_terms` (mots ajoutés) ;
  paramètre `expand="off"` pour chercher les mots exacts.
- Dictionnaires, du plus général au plus précis :
  1. fournis : `whoosh_memory/data/synonyms/fr.yaml` et `en.yaml` (quasi-synonymes courants) ;
  2. du profil : `<profil>/whoosh-memory/synonyms.yaml` (remplace une entrée fournie) ;
  3. de la collection : champ « Synonymes » du formulaire, ou `synonyms` dans `whoosh_collections`
     (s'ajoute à l'entrée).
- Format : `mot: [syn1, syn2]` (YAML) ou, dans le formulaire, `mot: syn1, syn2` par ligne. Sens unique.
  Une clé de plusieurs mots (`cheveux foncés: [noirs, bruns]`) ne s'applique que si tous ses mots
  sont dans la requête.
- **Pont français → anglais** pour les photos : case « Chercher aussi en anglais »
  (`query_bridge: fr-en`), dictionnaire `fr-en.yaml` d'environ 750 mots (vêtements, couleurs,
  cadrages, lieux, objets) : « robe rouge » trouve une légende « red dress ».
- `synonyms+prf` ajoute aussi des mots des meilleurs résultats (retour de pertinence), **seulement
  dans les outils** ; ces résultats passent par les mêmes filtres de visibilité que la requête.
- Le rappel automatique utilise les synonymes, jamais le PRF.

### Notes en cours de travail (façon Hindsight Thoughts)

Réglage `work_notes` (désactivé par défaut) et `work_notes_per_turn` (2).

- Le rappel automatique ne cherche qu'au message de l'utilisateur. Avec les notes, la mémoire suit
  aussi **le travail de l'agent** : à chaque nouvelle demande, puis toutes les 5 actions ou après
  un outil en échec, une recherche tourne **en arrière-plan** (rappel unifié : mêmes filtres de
  visibilité, collections privées, synonymes ; sans la conversation en cours).
- Un souvenir n'est envoyé que s'il partage au moins deux mots significatifs avec le travail,
  s'il est en tête de sa source, s'il n'est pas déjà dans le bloc du rappel ni déjà envoyé, et s'il
  n'a pas été déclaré périmé. **Aucun appel à un modèle.**
- La note est ajoutée au **résultat de l'outil suivant** (hook `transform_tool_result` de Hermes),
  ou au prochain rappel si le tour est fini : `[whoosh note #1] From memory (memory, id …): « … »`,
  avec la phrase la plus proche citée.
- L'agent répond `note #1: used | known | clear | outdated`. `used` et `outdated` ajustent le
  score de confiance du souvenir (`whoosh_feedback`) ; une note périmée n'est plus renvoyée dans
  la session.
- Dashboard, écran d'état : panneau **Notes en cours de travail** (notes, sources, verdicts).
  Journal : `whoosh-memory/notes.jsonl`.

### Dates, secrets et confiance

- **Dates dans les recherches** (`recall_dates`, activé) : « hier », « la semaine dernière », « ce
  mois-ci », « il y a 3 jours » (et en anglais). Le rappel automatique et `whoosh_search` (sans
  `since` / `until`) cherchent d'abord dans cette période, puis partout si rien n'y est trouvé ;
  `whoosh_search` renvoie alors `period`.
- **Secrets masqués** (`redact_secrets`, activé) : clés d'API (OpenAI, Anthropic, AWS, GitHub,
  GitLab, Google, Slack, Telegram), JWT, en-têtes `Bearer`, identifiants dans une URL, clés privées
  et `password=` / `API_KEY:` des **documents des collections** sont remplacés par
  `[secret masqué]` avant l'indexation (`secrets_masked` dans le bilan). Hermes masque déjà les
  conversations, les arguments d'outils et MEMORY.md avant de les transmettre au plugin.
- **Confiance** : `whoosh_feedback(id, verdict)` avec `helpful` (+0,05), `unhelpful` (−0,10) ou
  `outdated` (−0,25). Le poids d'un souvenir, borné entre 0,3 et 1,5, multiplie son score dans
  le rappel et dans `whoosh_search`. Fichier `whoosh-memory/feedback.json` du profil.

### Rappel unifié

Réglage `recall_mode` (page Mémoire de Hermes) : `blocks` (défaut, comportement d'avant) ou
`unified`.

- `blocks` : un bloc par source (souvenirs, veille, collections `recall`), chacun avec son budget.
- `unified` : chaque source est cherchée avec ses propres filtres (visibilité, collections privées,
  conversation en cours exclue), puis les résultats sont **fusionnés et classés ensemble** (RRF
  pondéré, comme `MultiIndexSearcher` de whoosh-ng) dans **un seul bloc** au budget
  `prefetch_max_chars`. Chaque ligne dit sa source : `[memory]`, `[research: <collection>]`,
  `[<collection>]`.
- `recall_weights` : `memory: 2, veille: 1, collections: 1` par défaut ; on peut aussi donner le nom
  d'une collection (`faq: 3`), et `0` retire une source.
- Outil `whoosh_recall(query, sources?, limit?, explain?)` : la même recherche à la demande
  (visible en mode `unified`) ; `explain=true` ajoute rang, poids et scores.
- Onglet Whoosh Memory, écran d'état : panneau **Tester le rappel**. Il montre le bloc qui serait
  injecté et le classement unifié ligne par ligne, vu d'une session locale.
- Surcoût mesuré : ≈ 20 ms par tour (`docs/PERF.md`).
- Qualité du rappel mesurée (Recall@1/5, MRR, rappel automatique, latence), comparée à ATLAS Memory sur le même corpus : `BENCHMARKS.md`, à refaire avec `scripts/bench.py`.

### Contrôler le contenu d'une collection (aperçu)

Bouton **Aperçu** de chaque collection (Webapp, Desktop) : ce que l'index contient vraiment, pour tous
les types.

- Répartition des valeurs de chaque champ « choix » et « mots-clés », nombre de valeurs vides ; un clic
  sur une valeur filtre les éléments. Les valeurs hors des choix et « indéterminé » sont signalées.
- Éléments page par page avec leurs valeurs ; filtre « seulement les éléments hors schéma » (champ
  obligatoire vide, valeur hors des choix, indéterminé) et filtre texte.
- Fichiers : nombre d'extraits indexés et texte réellement indexé. Veille et fiches : résumé et champs.
- Photos : vignette, modèle qui l'a décrite, **réponse brute du modèle** (conservée à partir de 0.19 ;
  « Redécrire » pour les photos plus anciennes), photos dont la description a échoué avec l'erreur,
  **test de la consigne et du schéma sur une image** sans rien indexer.
- **Images sensibles** : réglage `photos_sensitive_display` (onglet Whoosh Memory) — `blur` (défaut :
  floutées, un clic les montre), `hide` (pas affichées, vignette jamais téléchargée) ou `show`.
  Une image est sensible si ses valeurs correspondent à `photos_sensitive_rule` (défaut
  `niveau: nsfw` ; ex. `niveau: nsfw, sensuel; mots_cles: adulte`). S'applique à l'aperçu et au
  test de description ; le navigateur de dossiers montre des images pas encore décrites, donc non
  classées.
- Côté agent : `whoosh_collections(action="check", name=...)` donne le même bilan, en abrégé.
- Routes : `GET /collections/{name}/preview`, `GET /collections/{name}/item`,
  `POST /collections/{name}/test`, `POST /collections/{name}/redescribe`.

- **Contrat du schéma** (photos) : chaque réponse du modèle est validée avant l'indexation, avec
  les `FieldSpec` de whoosh-ng. Une valeur hors liste devient « indéterminé » (fiche **corrigée**) ;
  une réponse inexploitable ou sans champ obligatoire n'est pas indexée, est réessayée 3 fois puis
  **écartée**. L'aperçu montre le **rapport de qualité** (valides, corrigées, écartées, à
  réessayer), les valeurs inconnues fréquentes (un clic les ajoute aux choix) et les photos
  décrites avec un ancien schéma. Les fiches remplies par l'agent restent strictes : une valeur
  hors liste est refusée avec la liste attendue. Réglages conseillés du backend : `docs/VISION.md`.

### Schéma de champs pour chaque type, et collections de fiches

Chaque type de collection garde ses **champs de base** (chemin et texte pour un document, URL, résumé
et dates pour la veille…) et accepte des **champs ajoutés**, au même format que les photos, avec en
plus les types `date` (`AAAA-MM-JJ`) et `embedding` (recherche par le sens). Un schéma est proposé
pour chaque type (dans la langue de Hermes) et reste modifiable.

| Type (`kind`) | Champs ajoutés remplis par | Exemple de schéma proposé |
|---|---|---|
| `photos` | le modèle de vision | description, lieu, intérieur ou extérieur, cadrage, niveau du contenu (commun, suggestif, sensuel, nsfw), cheveux (choix avec « indéterminé »), mots-clés |
| `files` (documents) | les **métadonnées** du fichier : en-tête YAML d'un Markdown, propriétés d'un PDF ou d'un .docx (nom du champ ou nom proche : auteur / author, date / created, mots_cles / keywords / tags…) | auteur, date du document, mots-clés |
| `veille` | l'agent, avec `whoosh_veille_add(fields=…)` | type de source, pertinence |
| `records` (**fiches**, nouveau) | l'agent, avec `whoosh_collection_add(fields=…)` ; pas de dossier source | catégorie, statut, date, mots-clés |

```
whoosh_collections(action="types")    # types, champs de base et schéma proposé
whoosh_collections(action="create", name="lectures", kind="records",
                   description="Livres lus ou à lire, avec avis",
                   schema={"fields": [
                       {"name": "auteur", "type": "text", "required": true},
                       {"name": "statut", "type": "choice", "values": ["à lire", "lu"]},
                       {"name": "lu_le", "type": "date"},
                       {"name": "themes", "type": "keywords"}]})
whoosh_collection_add(collection="lectures", title="Dune", path="dune",
                      fields={"auteur": "Frank Herbert", "statut": "lu", "lu_le": "2024-03-12"})
whoosh_collection_search(collections=["lectures"], where={"statut": "lu", "lu_le": "2024"})
```

- **Validation.** Les valeurs données par l'agent sont vérifiées : une valeur hors liste, un nombre ou une
  date illisible, un champ inconnu ou un champ `required` manquant renvoie une erreur qui liste les
  champs attendus.
- **Filtres `where`** sur tous les types : choix, mots-clés, nombre (`{"min", "max"}`), date (`AAAA-MM-JJ`,
  préfixe `2026-11`, ou `{"min", "max"}`), texte.
- **Modifier un schéma.** Ajouter un champ se fait sans réindexer (les documents relisent leurs
  métadonnées au prochain `index`) ; changer le type d'un champ est refusé.
- **Recherche par le sens** (`{"type": "embedding", "source": ["champ1", "champ2"]}`) : le champ est
  enregistré dès maintenant et sera calculé quand whoosh-ng publiera la recherche vectorielle
  (`whoosh_modern.searching`, absent de la 5.4 sur PyPI) ; d'ici là, `list` indique
  `semantic_search: pending` et un filtre `where` dessus est refusé.
- **Modèles.** `whoosh_collections(action="templates", kind=…)` liste le schéma proposé, la galerie
  fournie (contacts, lectures, recettes, matériel, comptes rendus de réunion, veille technologique,
  photos souvenirs) et les modèles enregistrés ; `action="create", template="lectures"` part d'un
  modèle ; `action="save_template", name=<collection>, title=…` enregistre le schéma d'une collection
  (ou `schema` + `kind`) ; `delete_template` (admin) en retire un. Les modèles enregistrés sont
  **propres à l'agent** (`<profil>/whoosh-memory/templates.json`) : gérer les collections d'un profil ne
  permet pas de fournir des modèles aux autres. Ce sont des copies : les modifier ne change pas les
  collections existantes.
- **Partage entre agents, sur option** (`templates_shared`, désactivé par défaut). Activé, un **admin** peut
  enregistrer un modèle commun (`scope="shared"`, case « Partager avec tous les agents » dans la page),
  rangé dans `<racine Hermes>/whoosh-memory/shared-templates.json` et identifié `shared:<nom>` ; il n'est
  proposé qu'aux agents qui ont aussi activé l'option. Un agent autorisé non admin (cron, sous-agent)
  n'enregistre que dans son profil. *Mise à jour depuis la v0.16 : les modèles enregistrés alors dans
  `<racine Hermes>/whoosh-memory/templates.json` restent ceux du profil principal.*
- **Dans la page Whoosh Memory**, un assistant remplace le JSON : une ligne par champ (nom en clair, type,
  indication, valeurs possibles, obligatoire), boutons pour ajouter, déplacer, retirer, revenir au schéma
  proposé, et un mode avancé qui montre le JSON. « Partir d'un modèle » charge un modèle de la galerie
  ou un des tiens, « Enregistrer comme modèle… » garde le schéma en cours pour la suite.

## Collections de veille

La veille est un type de collection (`veille`) qui reçoit les recherches d'un agent de veille, en
général une tâche cron du même profil. On en crée autant que de sujets (ex. `veille-ia`,
`veille-erp`), depuis la page Whoosh Memory ou avec
`whoosh_collections(action="create", name="veille-ia", kind="veille", settings={...})`.
Une collection de veille n'a pas de dossier source : ses fiches viennent de `whoosh_veille_add`.

- **Une URL donne une fiche.** L'URL est normalisée (paramètres `utm_*` et `fbclid` retirés, `www.`
  ignoré). Une source revue met sa fiche à jour : thèmes fusionnés, `seen_count` incrémenté, ce qui
  donne un indice de tendance.
- **Réglages par collection** (`settings`) :

  | Réglage | Défaut | Rôle |
  |---------|--------|------|
  | `half_life_days` | `30` | Demi-vie de la fraîcheur : le score est multiplié par `0,5^(âge / demi-vie)` (0 : aucune décroissance). L'âge se calcule sur la date de publication, sinon sur la dernière collecte |
  | `max_age_days` | `180` | Purge des fiches non revues depuis ce nombre de jours (0 : jamais) |
  | `prefetch` | `false` | Injecter la veille récente avant les tours, dans un budget séparé |
  | `prefetch_top_k` | `2` | Nombre de fiches injectées |
  | `prefetch_days` | `30` | Fenêtre de fraîcheur du rappel |
  | `prefetch_max_chars` | `1200` | Budget de caractères du rappel |

- **Choix de la collection** : `whoosh_veille_add(collection=…)`. Sans `collection`, la fiche va dans
  la seule collection de veille existante ; s'il y en a plusieurs, l'outil demande laquelle. S'il n'y en
  a aucune, un admin ou un agent autorisé (cron) crée automatiquement la collection `veille`.
- **Recherche** : `whoosh_veille_search(collections=[…])`, toutes les collections de veille par défaut.
- **Purge** : au démarrage, à chaque « Indexer » et avec le bouton « Purger les anciennes » de l'onglet.
- **Migration** : l'ancien index `$HERMES_HOME/whoosh-memory/veille/` et les anciens réglages
  `veille_*` deviennent automatiquement la collection `veille` au premier démarrage.

Le cron charge bien le fournisseur de mémoire (`agent_context="cron"`) : ses propres échanges ne
sont pas mémorisés, mais l'outil `whoosh_veille_add` reste utilisable. **La tâche cron doit avoir le
toolset `memory` activé** pour que les outils du plugin lui soient proposés. Exemple de consigne :

> Cherche les nouveautés de la semaine sur l'IA locale. Pour chaque source pertinente, appelle
> `whoosh_veille_add` avec `collection="veille-ia"`, l'URL, un titre, un résumé de 2 à 5 phrases
> écrit avec tes mots, 2 à 4 thèmes courts et la date de publication si tu la connais.

## Skills fournis

Le plugin livre sept skills à l'agent, rédigés en anglais (noms inchangés pour ne pas casser les
tâches cron qui les chargent) (en lecture seule, non copiés dans `~/.hermes/skills/`) quand
whoosh-memory est le fournisseur de mémoire actif (`memory.provider`). L'agent les voit dans sa liste
de skills (`<available_skills>` du prompt, `skills_list`) et les charge avec
`skill_view(name="whoosh-memory:<nom>")`. Ils n'apparaissent pas dans la page **Skills** du Webapp
ni de Desktop : comme pour tout plugin, Hermes n'y liste que les skills installés sur le disque.
`code-mode` n'est proposé que si le plugin codemode est activé.

| Skill | Rôle |
|---|---|
| `whoosh-memory:memoire` | quand et comment chercher dans les conversations passées, lire un souvenir, mémoriser, oublier ; règles de confidentialité |
| `whoosh-memory:collections` | créer, indexer et interroger une collection de fichiers, y déposer des synthèses |
| `whoosh-memory:photos` | concevoir les champs d'une collection de photos, consigne, description par lots, recherche par critères |
| `whoosh-memory:veille` | enregistrer des sources de veille (tâche cron) et en faire la synthèse |
| `whoosh-memory:recherche-skills` | trouver le bon skill via l'index des skills avant de lire les fichiers |
| `whoosh-memory:diagnostic` | état de la mémoire, mode dégradé, configuration et dépannage du modèle de vision |
| `whoosh-memory:code-mode` | regrouper appels MCP et recherches dans un script codemode pour économiser des tokens |

## Économie de tokens

**Profil d'outils compact** (`tools_profile = compact`, par défaut). Les schémas des outils sont envoyés au
modèle à chaque tour. En mode compact, les descriptions sont courtes (les détails sont dans les skills,
chargés seulement quand ils servent) et certains outils ne sont proposés que là où ils servent :

| Contexte | Outils | Tokens par tour (environ) |
|---|---|---|
| `full` (avant 0.11) | 14 | 2 060 |
| Telegram, Discord… | 10 (sans diagnostic ni écriture de veille) | 1 170 |
| cron | 11 (avec `whoosh_veille_add`) | 1 300 |
| CLI, TUI, desktop | 14 | 1 490 |

`diagnostic_tools = always` remet les outils de diagnostic partout ; `tools_profile = full` revient au
comportement d'avant. `whoosh_collection_search` accepte `fields` pour ne renvoyer que certains champs des
photos.

**Plugin codemode** ([junbo-hh/hermes-codemode](https://github.com/junbo-hh/hermes-codemode)). Il permet à
l'agent d'écrire un script qui appelle les outils en boucle et ne renvoie que le résultat : une dizaine
d'appels MCP coûtent un seul tour. Il n'atteint que les outils du registre de Hermes (MCP et `extra_tools`),
pas ceux d'un fournisseur de mémoire. whoosh-memory enregistre donc quatre outils sans état de session dans
le toolset `whoosh-memory-code`, **éteint par défaut** (le modèle ne les voit pas en double) :
`wm_skill_search`, `wm_collection_search` (collections non privées), `wm_veille_search`, `wm_veille_add`.
Les conversations n'y sont pas, car leurs règles de confidentialité dépendent de l'auteur du message.

**Détection automatique** (`codemode_integration = auto`, par défaut). Au démarrage de la passerelle,
whoosh-memory regarde si codemode est activé dans le profil :

- **activé** : les quatre outils sont enregistrés et ajoutés à sa liste `extra_tools` (sans toucher au
  reste de la liste, avec l'écrivain de réglages de Hermes) ; le skill `whoosh-memory:code-mode` est
  proposé à l'agent ;
- **absent ou désactivé** : mode normal, rien n'est enregistré ni modifié ; `whoosh_stats`, l'onglet du
  la page Whoosh Memory et le message d'après installation expliquent ce que codemode apporterait et comment
  l'installer.

**codemode installé après whoosh-memory** : rien ne change avant le redémarrage de Hermes (codemode
l'exige). Au redémarrage, whoosh-memory enregistre ses outils, puis les ajoute à `extra_tools` à la
première conversation ou tâche cron ; codemode relit cette liste à chaque appel. Entre les deux,
la page Whoosh Memory et `whoosh_stats` indiquent « activé dans la configuration, redémarrage
nécessaire » (la passerelle note au démarrage, dans `whoosh-memory/runtime.json`, les outils qu'elle a
réellement chargés).

La page Whoosh Memory affiche l'état (« Économie de tokens ») et propose « Ajouter les outils » si la
liste a été modifiée à la main. `codemode_integration = off` laisse la configuration de codemode
intacte ; dans ce cas, ou en installation gérée, ajouter les outils à la main :

```yaml
# config.yaml du profil
plugins:
  entries:
    codemode:
      settings:
        extra_tools: [web_search, web_extract, wm_skill_search, wm_collection_search,
                      wm_veille_search, wm_veille_add]
```

Pour faire passer tous les MCP par codemode (leurs schémas ne sont plus envoyés à chaque tour) :
`agent.disabled_toolsets: ["mcp"]` selon la documentation de codemode.

## Versions et publication

Les versions sont calculées à partir des messages de commit ([Conventional Commits](https://www.conventionalcommits.org/fr/))
par [python-semantic-release](https://python-semantic-release.readthedocs.io), après un CI vert sur `main`
(workflow `Release`) :

| Commit | Effet |
|---|---|
| `fix(...): ...` | version corrective (0.11.0 → 0.11.1) |
| `feat(...): ...` | version mineure (0.11.0 → 0.12.0) |
| `feat!: ...` ou `BREAKING CHANGE:` dans le corps | version majeure (mineure tant que la version est en 0.x) |
| `perf` | corrective |
| `docs`, `ci`, `chore`, `test`, `style`, `refactor`, `build` | pas de nouvelle version |

Une release met à jour toutes les déclarations de version (`pyproject.toml`, `plugin.yaml`,
`whoosh_memory/__init__.py`, `dashboard/manifest.json`, les `SKILL.md` fournis), complète `CHANGELOG.md`,
crée le commit `chore(release): vX.Y.Z [skip ci]`, le tag `vX.Y.Z` et la release GitHub. Ne modifie pas
les numéros de version à la main ; un test vérifie qu'ils sont identiques.

- **Avant la fusion** : le workflow `Commits` vérifie les messages des commits de la PR et son titre
  (utilisé comme message en cas de « Squash and merge »).
- **En local** : `git config core.hooksPath .githooks` active un hook qui refuse un message non conforme
  (`scripts/check_commits.py`).
- **Release manuelle** : onglet Actions › Release › « Run workflow » (option pour forcer patch, minor ou
  major).
- **Catalogue Hermes** : après chaque release, le workflow `Catalog` ouvre (ou met à jour) au nom du
  propriétaire la PR du catalogue de plugins Hermes (`NousResearch/hermes-agent`,
  `plugin-catalog/whoosh-memory.yaml`) : ajout la première fois, puis montée du `sha` avec le lien de
  comparaison et l'extrait du CHANGELOG. Prérequis : un fork de `NousResearch/hermes-agent` et un secret
  `CATALOG_TOKEN` (jeton classique, droit `public_repo`). Modèle de l'entrée :
  `.github/catalog/whoosh-memory.yaml` ; `python scripts/catalog_entry.py --check` vérifie qu'il suit
  `plugin.yaml`.
- **Branche main protégée** contre les push directs : créer un secret `RELEASE_TOKEN` (jeton d'un admin,
  droit `contents: write`) ; sinon le `GITHUB_TOKEN` du workflow suffit.

## Interface : Webapp, Hermes Desktop et ancien dashboard

Hermes remplace le dashboard (`hermes dashboard`, déprécié) par le Webapp du gateway
(`hermes webapp`) et Hermes Desktop. Le plugin fournit les deux interfaces, générées à partir d'une
seule source (`ui/core.js`, `python scripts/build_ui.py`) et servies par le même backend
(`dashboard/plugin_api.py`, monté sous `/api/plugins/whoosh-memory/`) :

| Interface | Fichier | Où la trouver |
|---|---|---|
| Webapp et Hermes Desktop | `desktop/plugin.js` (Desktop Plugin SDK) | bouton **Whoosh Memory** dans la barre latérale (page `/whoosh-memory`) ; réglages dans ses onglets **Réglages** et **Vision** |
| Ancien dashboard | `dashboard/dist/index.js` | entrée **Whoosh Memory** de la section « Plugins » du menu, mêmes onglets |

La page est rangée en cinq onglets, toujours visibles en haut :

| Onglet | Contenu |
|---|---|
| **Vue d'ensemble** (par défaut) | chiffres (souvenirs, faits, entités, collections, skills) ; les collections en cartes, avec filtre, « + Nouvelle collection » (le formulaire s'ouvre au-dessus des cartes) et l'aperçu ; à droite les index internes (mémoire, skills, veille, vecteurs, dernière consolidation, taille) et l'activité récente |
| **Mémoire** | explorateur, graphe, conversations, test du rappel, notes de travail, mémoire de Hermes (MEMORY.md / USER.md), un panneau à la fois |
| **Partage & journal** | grille « quoi × à qui » et journal des accès |
| **Réglages** | tous les réglages généraux en 7 groupes (rappel automatique, recherche, faits et entités, contenu indexé, collections, confidentialité et accès, outils et intégrations), avec une recherche ; les réglages oui / non sont des interrupteurs (dont `recall_indicator`, groupe Rappel) |
| **Vision** | état du modèle de vision, réglages en sous-onglets (fournisseur, authentification, outil MCP, photos et vidéos) et **Tester** sur une image d'une collection de photos |

Les réglages ne se règlent **que** dans ces onglets : ni Configuration › Mémoire, ni
`hermes memory setup`, ni Paramètres › Plugins ne les montrent (`get_config_schema` renvoie `[]`,
ce que le contrat de Hermes permet). Un seul fichier derrière : `config.json`.

Détail :

- **Indexations** : nombre de documents des index mémoire, skills et veille, et une barre d'avancement
  par tâche en cours (index des skills, scan d'une collection, description de photos), avec l'élément en
  cours et le temps restant estimé, que la tâche ait été lancée depuis la page, par l'agent ou par cron.
  Dans le Webapp et Desktop, l'avancement arrive en direct (évènement `plugin.whoosh-memory.progress`),
  avec un relevé toutes les 3 s en secours ;
- liste des collections, avec le dernier passage (images décrites, en cache, en attente, erreurs),
  boutons **Indexer**, **Tout reconstruire**, **Modifier**, **Supprimer** ;
- création et modification d'une collection : type (photos, fichiers ou veille), description, champs
  (JSON), consigne et mode de consigne, réglages de veille, visibilité ;
- **navigateur de dossiers du serveur** : on parcourt les racines autorisées (`HERMES_HOME` et
  `collections_allowed_roots`), on voit le nombre d'images de chaque dossier et un aperçu, puis
  « Choisir ce dossier » ;
- **Réglages** : modèle de vision (backend, serveur MCP, consigne, clés d'API…) et règles des
  collections (racines autorisées, contextes d'agent gestionnaires). Les clés d'API sont
  enregistrées dans le `.env` du profil (API de Hermes), jamais dans `config.json` ;
- pour une collection de veille, le formulaire montre la fiche enregistrée pour chaque source (champs
  remplis par l'agent et champs tenus à jour automatiquement) ;
- une bulle d'aide (« ? » ou survol) sur chaque champ et chaque bouton.

**Langue** : la page suit la langue choisie dans Hermes (Paramètres › Apparence du Webapp et de
Desktop ; navigateur pour l'ancien dashboard), en français ou en anglais (anglais pour toute autre
langue). Les textes de
l'interface sont dans `ui/core.js` (français) et `ui/i18n_en.js` (anglais), ceux renvoyés par le
serveur dans `whoosh_memory/i18n.py` ; un test vérifie que tout texte a sa traduction.

**Activer l'interface**

- Le backend n'est chargé que si le plugin est dans `plugins.enabled` du profil
  (`hermes plugins enable whoosh-memory`).
- **Webapp / Desktop** : la partie interface est désactivée par défaut, comme pour tout plugin ; l'activer
  une fois dans **Capacités › Plugins** (ligne whoosh-memory, interrupteur de l'app). Hermes copie
  `desktop/plugin.js` dans `desktop-plugins/whoosh-memory/` de la machine qui sert le Webapp, y compris
  sur un serveur sans Desktop (Docker). Après une mise à jour du plugin : **Capacités › Plugins ›
  Rescan**, puis ⌘K › « Reload desktop plugins » dans le Webapp. Les données affichées sont celles de
  l'agent (profil) sélectionné.
- **Ancien dashboard** : l'onglet apparaît pour le profil affiché ; après une mise à jour,
  `curl http://127.0.0.1:9119/api/dashboard/plugins/rescan` ou redémarrer le dashboard.

Les routes sont protégées par l'authentification de Hermes et ne lisent rien en dehors des racines
autorisées. Les indexations lancées depuis la page tournent en arrière-plan pour le profil de la requête.

## Backend vision (pour les photos)

Le modèle qui décrit les photos se choisit avec `vision_backend`, dans l'onglet **Vision** de la
page Whoosh Memory.
Seuls les champs utiles au choix en cours s'affichent : avec un serveur MCP déclaré dans Hermes, la
page indique le transport et ne demande aucune authentification (l'URL, la commande et les en-têtes ne sont affichés nulle part) ; les
champs d'authentification n'apparaissent qu'en saisie manuelle ou pour une API OpenAI, et seulement
ceux du mode choisi.

| `vision_backend` | Quoi | Réglages |
|---|---|---|
| `none` (défaut) | Désactivé : aucune image n'est envoyée nulle part | — |
| `hermes` | Le modèle vision de Hermes, via la tâche auxiliaire `whoosh_memory_vision` (hérite de `auxiliary.vision`, modifiable dans l'écran des modèles auxiliaires) | Hériter du réglage vision demande `plugins.entries.whoosh-memory.llm.allow_task_override: true` |
| `mcp` | Un outil d'un serveur MCP (ex. moondream) : HTTP (SSE, streamable HTTP) ou stdio | `vision_mcp_server` : un serveur **déjà déclaré dans Hermes**, HTTP ou stdio (connexion et authentification reprises), ou `manuel` avec `vision_mcp_url` et `vision_mcp_transport` (HTTP). Puis `vision_mcp_tool`, `vision_mcp_image_arg` (vide : détection automatique), `vision_mcp_image_mode` (`base64`, `data_url`, `path`, `url`), `vision_mcp_prompt_arg` (nom du paramètre qui reçoit la consigne), `vision_mcp_schema_arg` (paramètre qui reçoit le JSON Schema des champs ; vide : détection, `none` : jamais), `vision_mcp_prompt` (texte de la consigne par défaut), `vision_mcp_extra_args` (JSON), `vision_mcp_path_map` et `vision_mcp_url_base` |
| `openai` | Une API compatible OpenAI (`/chat/completions` avec images) : Ollama, LM Studio, vLLM, cloud | `vision_openai_base_url`, `vision_openai_model`, `vision_openai_json_mode` |

Avec un serveur MCP déclaré dans Hermes (`mcp_servers` du profil), rien d'autre n'est à saisir. Le
plugin réutilise d'abord la connexion que Hermes a déjà ouverte pour ce serveur (n'importe quel
transport, OAuth compris) ; sinon il s'y connecte lui-même : en HTTP avec l'URL et les en-têtes
déclarés, ou en stdio en lançant la commande déclarée (`command`, `args`, `env`, `cwd`). Un serveur
OAuth n'est utilisable que par la connexion de Hermes. L'outil `whoosh_vision_mcp_list` liste les
serveurs (nom, transport, connexion de Hermes active ou non ; jamais l'URL, la commande ni les en-têtes), puis les outils d'un serveur et leurs
paramètres. Les serveurs proposés sont ceux du profil affiché en haut de la page de réglages. En mode `manuel` et pour `openai`, l'authentification se règle avec `vision_auth` (`none`, `bearer`,
`header` avec `vision_auth_header`, ou `basic` avec `vision_auth_username`). Le secret est un champ
masqué que Hermes range dans le `.env` du profil (`WHOOSH_MEMORY_VISION_TOKEN`) : il n'est jamais
écrit dans `config.json`.

La consigne générée pour les champs est en anglais ; le modèle écrit les valeurs dans la langue de
`photos_language` (`auto` : celle de Hermes, français ou anglais ; sinon un nom de langue, ex.
`German`). Changer ce réglage ne redécrit pas les photos déjà en cache. Dans la consigne d'une
collection, `{fields}` (ou `{champs}`) est remplacé par la liste des champs.

Les images sont réduites à 1280 px avant l'envoi si Pillow est installé. Le backend `mcp` demande le
SDK `mcp`, fourni par l'extra `mcp` de Hermes.

## Configuration

Fichier : `$HERMES_HOME/whoosh-memory/config.json`. Tous les réglages se modifient dans les onglets
**Réglages** et **Vision** de la page Whoosh Memory ; les réglages de veille sont propres à chaque
collection de veille.

| Clé | Défaut | Rôle |
|-----|--------|------|
| `index_sessions` | `true` | Indexer chaque tour de conversation |
| `prefetch_top_k` | `3` | Nombre de souvenirs injectés avant un tour |
| `prefetch_min_coverage` | `0.3` | Part (0 à 1) des mots de la question, pondérés par leur rareté, qu'un souvenir doit contenir pour être injecté avant un tour ; `0` : aucun seuil. Les outils de recherche ne sont pas filtrés |
| `prefetch_max_chars` | `3000` | Budget de caractères du contexte injecté |
| `prefetch_bot_turns` | `false` | Rappeler aussi, dans un groupe, les messages d'autres bots (toujours cherchables, marqués `author_is_bot`) |
| `prefetch_current_session` | `false` | Rappeler aussi les échanges de la conversation en cours (déjà dans le contexte : les réinjecter fait répéter l'agent) |
| `recall_indicator` | `false` | Ligne « 🧠 whoosh-memory — recalled N memories » dans le chat ; `true` l'affiche. Le rappel a lieu dans tous les cas. Interrupteur dans l'onglet Réglages, groupe Rappel automatique |
| `skills_index` | `true` | Indexer le contenu des skills |
| `skills_max_file_kb` | `256` | Taille maximale d'un fichier annexe indexé |
| `recall_scope` | `auto` | Règles de visibilité des souvenirs (`auto` ou `all`) |
| `admin_user_ids` | — | Utilisateurs admin, séparés par des virgules |
| `admin_platforms` | `cli,tui,desktop` | Plateformes considérées comme admin |
| `collections_manager_contexts` | `cron` | Contextes d'agent autorisés à gérer les collections (onglet) |
| `collections_allowed_roots` | — | Racines indexables en plus de `HERMES_HOME` (onglet) |

L'index est stocké dans `$HERMES_HOME/whoosh-memory/index/`, un index par profil Hermes.

**Listes fermées dans le tableau de bord.** Un réglage à choix se règle dans une liste, jamais en
texte libre. Une valeur enregistrée absente de la liste reste affichée, marquée « introuvable ».
- **Modèles** : la liste vient de ce qui est disponible, avec un bouton pour la relire. Modèles
  d'embeddings du fournisseur choisi (registre libembedding-ng, fastembed, cache Hugging Face pour
  sentence-transformers, modèles installés dans Ollama) ; rerankers de libembedding-ng ; modèles
  d'une API de vision compatible OpenAI (`GET /models`). ● marque un modèle déjà téléchargé. Les
  modèles que libembedding-ng refuse pour leur licence ne sont pas proposés (sauf
  `LIBEMBEDDING_ALLOW_RESTRICTED_LICENSES=1`).
- **Serveur MCP de vision** : outil et arguments (image, consigne, schéma) choisis parmi ce que le
  serveur expose ; idem pour l'outil des vidéos reçues.
- **Plusieurs choix** : plateformes admin (celles de Hermes) et contextes gestionnaires
  (`primary`, `subagent`, `cron`, `flush`) se cochent.
- **Dossiers autorisés** : choisis en naviguant (« Parcourir… »), dossiers seulement ; dossiers
  cachés et dossiers d'identifiants (`.ssh`, `.hermes`…) jamais montrés.

## Comportement

- **Sans blocage.** Les écritures passent par une file traitée par un thread unique (`spawn_context_thread`).
- **Contextes secondaires.** Les sessions `cron`, `subagent` et `flush` n'écrivent rien.
- **Mode dégradé.** Sans whoosh-ng, le plugin bascule sur un BM25 en pur Python (`index_bm25.json`).
- **Vie privée.** Aucun dossier personnel (documents, photos) n'est indexé par défaut.

## Explorer, épingler, oublier, exporter

L'écran État du tableau de bord a un panneau **Explorer la mémoire** :

- **Parcourir** : tous les souvenirs du profil (tours, faits, notes, MEMORY.md), du plus récent au
  plus ancien, filtrés par mots et par type.
- **Épingler** : le souvenir monte dans le rappel (score × 1,5) et échappe à la durée de
  conservation. L'agent peut aussi épingler, avec `whoosh_feedback` et le verdict `pin` / `unpin`.
- **Oublier** : le souvenir, les faits qui n'avaient que lui pour source, leurs documents et leurs
  réglages de confiance.
- **Exporter / importer** : un fichier JSONL versionné (`whoosh-memory-export`, version 1) avec
  les souvenirs, tous les faits (historique compris) et les épinglages. Les vecteurs ne sont pas
  exportés : ils sont recalculés à l'arrivée. Un import ne double rien : même identifiant, même
  souvenir.
- **Durée de conservation** (`memory_retention_days`, onglet Réglages) : au démarrage, les
  tours de conversation plus anciens sont supprimés, sauf les épinglés. Les faits, notes et
  entrées de MEMORY.md restent. Avec 0 (défaut), tout est gardé.

## Faits tirés des conversations (optionnel)

Avec **Faits tirés des conversations** (`facts_extraction`, onglet Réglages), le
modèle auxiliaire de Hermes lit chaque conversation terminée et en extrait les faits durables :
préférences, décisions, engagements, faits sur les projets et les personnes.

- Chaque fait garde :
  - ses **sources** : les tours de la conversation ;
  - ses **dates** : valable depuis, jusqu'à, enregistré le ;
  - sa **certitude** : dit tel quel, ou déduit (marqué « supposé »).
- **Une nouvelle valeur remplace l'ancienne sans l'effacer** : « préfère Python » puis « préfère
  Rust » donne un fait actuel et un fait remplacé, avec sa date de fin. L'agent consulte
  l'historique avec `whoosh_facts` (`history`).
- Les faits actuels sont des souvenirs comme les autres : le rappel automatique et `whoosh_search`
  les trouvent. Quand un fait est injecté, ses tours sources ne le sont pas, ce qui économise des
  jetons.
- **Visibilité** : un fait garde celle de sa conversation. Un fait d'un groupe ne sort pas du
  groupe et ne remplace jamais un fait d'une conversation privée.
- **Oubli** : oublier les tours d'un fait (`whoosh_forget`) retire le fait s'il n'a plus d'autre
  source.
- **Coût** : un appel au modèle par conversation, en fin de conversation. Le modèle se règle dans
  `auxiliary.whoosh_memory_facts` de config.yaml. Les faits sont rangés dans
  `$HERMES_HOME/whoosh-memory/facts.db` (SQLite).

### Ce qui était vrai à une date

`whoosh_facts(action="at", subject="user", date="2026-03-01")` donne, pour chaque attribut, la
valeur vraie ce jour-là.

- **Début** d'une valeur : sa date de validité, sinon sa date d'enregistrement.
- **Fin** : quand elle a été remplacée.
- **Raccourci** : `history` et `at` acceptent aussi l'`id` d'un fait à la place du sujet et de
  l'attribut.

### Consolidation des faits

Au démarrage, au plus une fois par jour (`consolidation_interval_hours`), le plugin fait le ménage
dans les faits. Il le fait aussi plus tôt, après une extraction, dès que
`consolidation_min_new_facts` faits (30 par défaut) ont été ajoutés ou modifiés depuis le dernier
passage, au plus une fois par heure. Rien n'est effacé : les faits remplacés restent dans l'historique.

- **Toujours, sans modèle** : deux faits du même propriétaire et du même sujet dont les mots se
  recouvrent presque entièrement sont fusionnés. Le plus récemment confirmé est gardé, avec les
  sources des deux.
- **Avec Consolidation des faits par le modèle** (`facts_consolidation`), le modèle auxiliaire
  relit les faits de chaque sujet, 10 sujets au plus par passage :
  - il fusionne les doublons formulés autrement ;
  - il remplace une valeur périmée par la plus récente ;
  - il signale les contradictions sans trancher : les faits sont marqués « à revoir », avec la
    raison, visible par l'agent et dans le tableau de bord ;
  - il écrit un **résumé** du sujet, indexé comme souvenir. Un fait retiré ou remplacé supprime les
    résumés qui le citaient ; ils sont refaits au passage suivant.

**Rangement annulable.** Chaque opération appliquée (fusion, remplacement, résumé, contradiction
signalée) est écrite dans un journal avec de quoi la défaire. Le tableau de bord (vue d'ensemble,
« Rangement des faits ») liste les derniers passages, chacun avec un bouton **Annuler** : les faits
reprennent leur état d'avant, les résumés supprimés reviennent. Un fait que vous avez retiré ou
remplacé à la main depuis n'est pas touché.

- `consolidation_max_ops` (20 par défaut) plafonne les opérations d'un passage ; le reste est repris
  au passage suivant. 0 : sans plafond.
- `consolidation_mode` : `auto` (par défaut) applique ; `plan` propose seulement. En mode `plan`,
  le plan reste en attente dans le tableau de bord jusqu'à « Appliquer le plan » ou « Écarter le
  plan », et le modèle n'est pas rappelé tant qu'un plan attend.

### Entités et relations

Avec **Entités et relations** (`entities_extraction`, qui demande les faits), le même appel au
modèle que les faits relève aussi les personnes, projets, organisations, lieux et outils nommés, et
leurs liens (« Lina travaille sur whoosh-ng »). Cela ne coûte pas d'appel en plus.

- **Provenance** : chaque entité et chaque relation garde ses tours sources et la visibilité de la
  conversation. Une entité d'une conversation de groupe n'est jamais fusionnée avec celle d'une
  autre conversation.
- **Noms réutilisés** : les entités déjà connues sont données au modèle pour qu'il reprenne leur
  nom ; un alias renvoie à la même entité.
- **Recherche** : chaque entité est indexée comme souvenir, avec son nom, son type, ses alias et
  ses relations. La recherche ordinaire la trouve.
- **Outil `whoosh_entities`** :
  - `list` : filtre par mots ou par type ;
  - `show` : une entité, ses relations et les faits qui la concernent ;
  - `path` : comment deux entités sont liées, en trois relations au plus ;
  - `delete` : retire une entité erronée.
- **Graphe** : les entités et leurs relations apparaissent dans le graphe de la mémoire du
  tableau de bord (ci-dessous).

### Vue par conversation

La page d'état du tableau de bord liste les **conversations** retenues, avec leur date, leurs
participants, le nombre d'échanges, d'échecs d'outils et de médias. On peut les filtrer par mots.

Une conversation ouverte montre, dans l'ordre, ce que la mémoire a fait :
- les échanges ;
- les rappels automatiques et les outils de mémoire utilisés (journal des accès) ;
- les notes envoyées pendant le travail, avec leur verdict ;
- les actions et échecs d'outils ;
- les médias reçus ;
- en tête, les faits tirés de la conversation.

Routes `GET /memory/sessions` et `GET /memory/session?id=`.

### Graphe de la mémoire, façon Obsidian

La page d'état du tableau de bord montre **tous les souvenirs et leurs liens de provenance**.

- **Nœuds** : notes, faits, résumés, entités, médias reçus, délégations, échecs d'outils, entrées
  de MEMORY.md, et une conversation par session (ses tours regroupés).
- **Liens** :
  - un fait est relié aux conversations dont il vient ;
  - un résumé, aux faits qu'il résume ;
  - une entité, à ses relations, aux faits de même sujet et aux souvenirs qui citent son nom ;
  - une note, un média ou une délégation, à la conversation où il est né.
- **Disposition et navigation** : la disposition se fait par forces. La molette zoome, le
  glisser déplace, le survol éclaire les voisins. Un clic ouvre un panneau avec le texte, les
  liens, et les boutons pour épingler ou oublier le souvenir.
- **Filtres et vue locale** : filtres par type et mots mis en évidence. La **vue locale** montre
  un souvenir et ses voisins, à 1, 2 ou 3 liens.
- **Limites** : 300 nœuds par défaut, les plus liés d'abord. Tout est calculé à la demande
  (`GET /memory/map`), sans modèle.
- **Oubli** : oublier les tours retire les relations qui n'avaient qu'eux pour source, puis les
  entités devenues orphelines. L'export JSONL inclut entités et relations.

### Résumé court des documents des collections

Réglage `collection_summaries`, désactivé par défaut. Chaque document d'une collection locale
reçoit un résumé d'une phrase. Le rappel automatique montre ce résumé plutôt qu'un extrait, et
`whoosh_collection_search` l'ajoute à chaque résultat (champ `summary`).

- **Modèle** : le résumé est écrit par le modèle auxiliaire de Hermes, tâche
  `whoosh_memory_summaries` (réglable dans `auxiliary:` de la config Hermes).
- **Quand** : en arrière-plan, après chaque indexation et au démarrage, jamais pendant un tour.
  `collection_summaries_per_run` (20) limite le nombre de documents résumés par passage.
- **Changements** : un document modifié est résumé de nouveau, un document inchangé jamais.
- **Contenu** : les secrets sont masqués avant l'envoi au modèle ; les collections de photos
  gardent leur description.
- **Stockage** : `collections/<nom>/summaries.json`.

### Réécrire les messages longs pour le rappel

Réglage `query_rewrite`, désactivé par défaut. Pour un message long (`query_rewrite_min_chars`,
280 caractères), le rappel cherche une courte question de recherche plutôt que le message entier.
C'est utile pour un log collé ou une consigne détaillée, où les mots utiles sont noyés.

- **Modèle** : la question est écrite par le modèle auxiliaire de Hermes, avec le helper commun
  aux fournisseurs de mémoire (`plugins.memory.query_rewrite`, tâche `memory_query_rewrite`).
- **Coût** : un appel au modèle par message long. La réponse est gardée en cache pour le même
  message.
- **Repli** : en cas d'échec, le message est cherché tel quel.

### Profil de l'utilisateur

En conversation privée, le rappel commence par le **profil** de la personne qui écrit, réglage
`user_profile`, actif dès que les faits le sont. Il ne demande aucun appel au modèle, ne paraît
jamais dans un groupe et ne dépasse pas `user_profile_max_chars` (500 caractères).

- **Avec les faits seuls** : ce que les faits disent d'elle (sujet `user`), contraintes et
  préférences d'abord, faits déclarés avant faits supposés.
- **Avec la consolidation par le modèle** : le résumé du sujet `user` qu'elle a écrit.

Les faits déjà dans le profil ne sont pas répétés dans le rappel.

### Synthèse : `whoosh_reflect`

Avec **Outil de synthèse** (`reflect_tool`, désactivé par défaut), l'agent dispose de
`whoosh_reflect`, qui répond à une question en combinant plusieurs souvenirs : ce qui a changé,
ce qui a été décidé, une chronologie.

- **Rappel** : c'est le rappel unifié habituel (visibilité, collections, sens), élargi à 12
  souvenirs.
- **Modèle** : le modèle auxiliaire de Hermes (tâche `whoosh_memory_reflect`, configurable sous
  `auxiliary.whoosh_memory_reflect`) répond uniquement à partir de ces souvenirs.
- **Réponse** : la réponse, une confiance (high, medium, low, none), les souvenirs utilisés (id et
  extrait) et ce qui manque.
- **Coût** : un appel au modèle par question, et rien n'est écrit en mémoire.

### Reclassement par cross-encoder (optionnel)

`rerank_model`, vide par défaut, désigne un cross-encoder local de libembedding-ng. Il relit les
`rerank_candidates` premiers résultats (20) avec la question et les remet dans l'ordre.

- **Où il s'applique** : à `whoosh_search` et à `whoosh_reflect`. Au rappel automatique,
  seulement avec `rerank_in_recall`.
- **Mesures** (`BENCHMARKS.md`) : sur CPU, les modèles disponibles n'améliorent pas le classement
  hybride, ou sont trop lents. C'est pourquoi le réglage est désactivé par défaut.

### Classement : récence, importance, et pourquoi ce souvenir

Le score de recherche de chaque souvenir rappelé est multiplié par plusieurs facteurs :
- archive de MEMORY.md (`memory_archive_weight`) ;
- confiance apprise par les retours, ×1,5 si le souvenir est épinglé ;
- **récence** : jusqu'à +20 % pour un souvenir tout récent, la moitié au bout de
  `recency_half_life_days` jours (`recency_boost`, 0 pour désactiver) ;
- **importance** : un fait confirmé dans plus de deux conversations gagne jusqu'à +20 %.

La page « Tester le rappel » montre, pour chaque souvenir, **pourquoi** il est rappelé : part des
mots trouvés, proximité de sens, épinglage, confiance, archive, récence, confirmations.

### Notes qui expirent

`whoosh_add(..., expires="2027-03-01")` crée une note qui n'est plus vraie après une date. On peut
aussi donner une durée : `"30d"`, `"12h"`, `"2w"`. Exemples : un code provisoire, des travaux
jusqu'à vendredi.

- **Après la date** : la note n'est plus rappelée ni trouvée, puis elle est supprimée de l'index
  au démarrage suivant.
- **Registre** : `whoosh-memory/expiry.json`.

### Mémoire visuelle : médias reçus

Hermes efface de son cache, au bout de 24 h, les photos, GIF et vidéos qu'on envoie à l'agent.
Avec **Mémoire visuelle** (`media_memory`, désactivée par défaut), le plugin les garde. Trois
modes :

- **`auto`** : chaque média reçu est gardé d'office ;
- **`tool`** : l'agent décide avec `whoosh_media_keep`, en ajoutant éventuellement une note ;
- **`off`** : rien n'est gardé.

Pour chaque média gardé :

- **Copie** : une copie durable dans `whoosh-memory/media/`, dédoublonnée.
- **Description** : par le modèle de vision des réglages. Les vidéos et GIF passent par l'outil MCP
  `media_video_tool` (ex. `analyze_animation_json`) ; si ce réglage est vide, ils sont gardés sans
  description.
- **Souvenir** : un souvenir de type `media` (qui l'a envoyé, où, description, chemin de la copie)
  avec la visibilité de la conversation. Un média reçu dans un groupe ne ressort que dans ce
  groupe.
- **Oubli** : oublier le souvenir supprime la copie.

### Mémoire des actions

Réglage `index_actions`, actif par défaut. À chaque tour, les outils appelés par l'agent et leur
résultat sont résumés en un souvenir : arguments principaux, réussite ou échec avec l'erreur.

- **Ce qui compte comme échec** : code de sortie non nul, champ `error`, trace Python, « Permission
  denied »…
- **Outils ignorés** : ceux du plugin.
- **Échec** : le souvenir s'intitule « Échec d'outil — … » et peut ressortir au rappel
  automatique, pour que l'agent ne refasse pas une commande qui a déjà échoué de la même façon.
- **Réussite** : le souvenir s'intitule « Actions — … » et se cherche à la demande (« quelle
  commande pour la sauvegarde ? »).
- **Faits** : l'extraction des faits voit aussi ces résumés et peut en tirer une leçon durable.

### Compression, sous-agents, renommage

- **Compression.** Quand Hermes compresse une longue conversation (`on_pre_compress`), le plugin
  lui donne les souvenirs durables qui la concernent : faits, résumés, notes, entrées de
  MEMORY.md. Le résumé les garde ainsi. Il n'y a pas d'appel au modèle, la visibilité de la
  conversation est respectée, et l'extraction des faits de la session est lancée. Réglage
  `pre_compress_hints`.
- **Sous-agents.** Le travail d'un sous-agent (`on_delegation`) devient un souvenir de la
  conversation, de type `delegation` : la tâche et son résultat. Réglage `index_delegations`.
- **Renommage d'un agent.** Renommer un agent (`on_profile_renamed`) met à jour les partages
  (`shares`) des autres agents.

### Partage entre agents et journal des accès

**Partage.** Chaque agent (profil Hermes) décide de ce qu'il partage, et avec qui, à un seul
endroit : la grille « quoi × à qui » de son tableau de bord. Une ligne par contenu (chaque
collection, les faits, les entités et relations), une colonne par autre agent ; une case cochée
ouvre ce contenu à cet agent. Réglage `shares` :

```json
{"shares": {"default": ["coll:maison", "facts"], "bob": ["coll:recettes", "entities"]}}
```

**Collections.** L'agent voit les collections qu'on lui ouvre en lecture seule, sous le nom
`agent/collection`, dans `whoosh_collections list` et `whoosh_collection_search`. Il ne peut ni y
écrire ni les modifier, et le rappel automatique ne s'en sert pas. Une collection privée ne se
partage jamais. Rien n'est copié : l'index du propriétaire est lu directement. Décocher une case
coupe l'accès en moins de 30 secondes.

**Faits et entités** (non cochés par défaut) :
- ils apparaissent dans `whoosh_facts` et `whoosh_entities` de l'autre agent, avec un champ
  `agent` et un id `agent/…` ; `retract` et `delete` les refusent ;
- l'autre agent n'en voit que ce que **ses propres** règles de visibilité autorisent (dans un
  groupe, ce qui a été dit dans ce groupe ; en privé, les échanges de l'utilisateur) ;
- la base du propriétaire est ouverte en lecture seule (SQLite `mode=ro`), rien n'est copié ;
- chaque lecture est écrite dans le journal du propriétaire ; le rappel automatique de l'autre
  agent ne s'en sert pas.

**Ancien format.** `share_with`, le drapeau `shared` des collections, `share_facts` et
`share_entities` sont encore lus tant que `shares` n'existe pas (tout ce qui était coché était
ouvert à tous les agents de `share_with`). Le premier enregistrement depuis la grille les remplace.

**Journal des accès** (réglage `access_log`, actif par défaut). Une ligne par lecture de la
mémoire : outils de recherche, rappel automatique (quand il injecte quelque chose) et outils de
collections. Chaque ligne donne la date, l'agent, l'action, la cible, la requête (secrets masqués),
le nombre de résultats, l'utilisateur et la conversation. Les accès d'un autre agent à une
collection, à des faits ou à des entités partagés sont écrits dans le journal du propriétaire
(↘ dans le tableau de bord). Le journal se consulte et se filtre dans le tableau de bord.
Fichier `access.jsonl`, limité à 2 Mo, avec un ancien fichier gardé.

## Recherche par le sens (embeddings, optionnel)

Par défaut, la mémoire cherche par les mots (BM25, synonymes). Avec un modèle d'embeddings local,
elle cherche aussi par le sens : une question formulée autrement retrouve le souvenir.

1. Rien à installer : `libembedding-ng` (léger, CPU) vient de l'extra `libembedding` de
   whoosh-ng, déclaré par le plugin et installé par Hermes avec lui sur Linux x86_64 et aarch64, Windows x64 et macOS 14+ (Apple
   Silicon). Ailleurs (Raspberry Pi 32 bits, Mac Intel, Android), il n'a pas de roue compatible
   avec tous les systèmes : la mémoire reste en BM25.
2. Dans l'onglet Réglages, groupe Recherche : **Recherche par le sens** = `libembedding` et
   **Modèle d'embeddings** = `multilingual-e5-small` (défaut, multilingue, 384 dimensions). Le
   modèle est téléchargé au premier usage.
3. Redémarrer Hermes.

`fastembed`, `sentence-transformers` et `ollama` restent possibles s'ils sont déjà dans
l'environnement de Hermes (le tableau de bord ne propose que ceux qui y sont), mais le plugin ne
les déclare pas : ils sont lourds, et un paquet installé à la main avec `pip` est effacé à la
prochaine mise à jour de Hermes.

Fonctionnement :

- Chaque souvenir reçoit un vecteur **en arrière-plan**, dans le thread d'écriture, jamais pendant
  un tour. Les souvenirs existants sont rattrapés par lots de 32. L'écran État du tableau de bord
  affiche l'avancement.
- La recherche devient **hybride** (mots + sens, fusion RRF) une fois **tous** les souvenirs
  vectorisés. Avant, elle reste par mots.
- **Changer de modèle** relance le calcul de tous les vecteurs, sans jamais mélanger les vecteurs de
  deux modèles. Le modèle de chaque vecteur est enregistré avec lui (`emb_model`).
- **Visibilité** : les filtres (conversation, utilisateur, groupe) s'appliquent aussi aux résultats
  vectoriels. Cela demande whoosh-ng 8 ou plus.
- **Rappel automatique** : en plus du seuil par mots (`prefetch_min_coverage`), un souvenir proche
  par le sens passe si sa similarité atteint `prefetch_min_similarity`. La valeur 0 prend le seuil
  conseillé pour le modèle, à affiner avec `scripts/bench.py --embedding-provider …`.
- Dimension : le modèle doit produire autant de valeurs que l'index (384 par défaut). Sinon,
  l'écran État le signale et la recherche reste par mots.

Le module d'images (`images.py`) n'est pas branché sur le fournisseur dans cette version.

## Développement

```bash
pip install whoosh-ng pytest
# contrat Hermes réel (module 100 % bibliothèque standard)
mkdir -p .hermes-contract/agent && touch .hermes-contract/agent/__init__.py
curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/agent/memory_provider.py \
  -o .hermes-contract/agent/memory_provider.py
pytest
```

Le contrat relevé dans le code source de Hermes est documenté dans [docs/HERMES_CONTRACT.md](docs/HERMES_CONTRACT.md).

## Licence

MIT, © dorel14.
