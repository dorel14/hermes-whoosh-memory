# Changelog

Généré par [python-semantic-release](https://python-semantic-release.readthedocs.io) à partir des
messages de commit. Les versions antérieures à 0.11.0 sont décrites dans les pull requests du dépôt.

<!-- version list -->

## v0.23.2 (2026-12-28)

### Bug Fixes

- **catalog**: Hook déclaré, serveurs MCP sans détail de connexion pour le modèle
  ([`6c006bf`](https://github.com/dorel14/hermes-whoosh-memory/commit/6c006bfb80d8aea84a2069b4f5ba4c05ba16e77a))


## v0.23.1 (2026-12-27)

### Bug Fixes

- **search**: La recherche par le sens filtrée rend bien les souvenirs autorisés
  ([`e652821`](https://github.com/dorel14/hermes-whoosh-memory/commit/e6528217298422e096b3f40e0995cacbe5ee0e37))


## v0.23.0 (2026-12-26)

### Bug Fixes

- **dashboard**: Keep the memory graph inside its frame
  ([`4fa4e76`](https://github.com/dorel14/hermes-whoosh-memory/commit/4fa4e76e12820418164e59003f57f0ead8b7ea8c))

- **memory**: Mask secrets in tool-call summaries
  ([`e5fee11`](https://github.com/dorel14/hermes-whoosh-memory/commit/e5fee11ed55903ba6076ed739e399f2859621816))

- **memory**: Start the work-notes check thread with spawn_context_thread
  ([`9627c36`](https://github.com/dorel14/hermes-whoosh-memory/commit/9627c36435e44d91fc48ddf784fe6e21d85d8969))

- **privacy**: Find authors by Hermes' hashed ID and never show raw IDs
  ([`acf4748`](https://github.com/dorel14/hermes-whoosh-memory/commit/acf474841f1108cbd6482bf9a8006e7df53ee018))

- **recall**: Relevance threshold for automatic recall
  ([`796df3b`](https://github.com/dorel14/hermes-whoosh-memory/commit/796df3bf2603c6199c50d4b0ec7302937f6a1e04))

- **search**: Multi-word synonyms no longer break collection searches
  ([`ee9a4d0`](https://github.com/dorel14/hermes-whoosh-memory/commit/ee9a4d08c7763c0721acf63367a9664447a4ceec))

### Build System

- **deps**: Declare every runtime dependency to Hermes' package manager
  ([`4eb4622`](https://github.com/dorel14/hermes-whoosh-memory/commit/4eb4622b2e6d38a7577b6b2ec0a8b12c60605d10))

- **deps**: Get libembedding-ng through whoosh-ng's libembedding extra
  ([`9a17661`](https://github.com/dorel14/hermes-whoosh-memory/commit/9a17661147b3e0b03996362e1533f8302b553945))

- **deps**: Whoosh-ng 8.0.1 et libembedding-ng 2.2+, contournements retirés
  ([`8d59ef0`](https://github.com/dorel14/hermes-whoosh-memory/commit/8d59ef0d26e537fdd90ab8d7f5b9c8041bb61200))

### Documentation

- **bench**: Portée des mesures de reclassement précisée
  ([`4333418`](https://github.com/dorel14/hermes-whoosh-memory/commit/4333418969bfe54f17090fb7da0b93d9178265f8))

- **bench**: Reproducible recall measurements
  ([`c385cbf`](https://github.com/dorel14/hermes-whoosh-memory/commit/c385cbf71365b749638b889bd53ddda25f7a043b))

- **bench**: Rerankers multilingues de libembedding-ng 2.3 mesurés
  ([`4d8787a`](https://github.com/dorel14/hermes-whoosh-memory/commit/4d8787ae0066f99461afd90f8ba46a613c994caa))

- **skills**: Teach the new tools (facts, entities, reflect, sharing, videos)
  ([`7c57dd3`](https://github.com/dorel14/hermes-whoosh-memory/commit/7c57dd34d044907af1163055051f526fc19d6ae2))

### Features

- **collections**: Per-collection MCP tool and video collections
  ([`21aac36`](https://github.com/dorel14/hermes-whoosh-memory/commit/21aac36c5703a86968eae13f937d68696b1e1e02))

- **dashboard**: Closed lists, available models and a folder browser
  ([`464f1f6`](https://github.com/dorel14/hermes-whoosh-memory/commit/464f1f65cd26c9f73aaf876f2cee17668d31cb14))

- **dashboard**: Obsidian-like memory graph
  ([`b4de232`](https://github.com/dorel14/hermes-whoosh-memory/commit/b4de232f7554f7fd6e654c68fc49571ad5a0546c))

- **dashboard**: Per-conversation view of what the memory did
  ([`7cbbffb`](https://github.com/dorel14/hermes-whoosh-memory/commit/7cbbffbddb7006ca0cebf691f21faa32cbf861a7))

- **dashboard**: Tabbed page with overview, settings and vision views
  ([`52ce6b2`](https://github.com/dorel14/hermes-whoosh-memory/commit/52ce6b273019c573bf52fff62201804113e9bad3))

- **memory**: Entities and relations extracted with facts
  ([`aa22d61`](https://github.com/dorel14/hermes-whoosh-memory/commit/aa22d61b296fb2656aff295ba04d4239895ea9b4))

- **memory**: Explorer, pinning, full forgetting, export and import
  ([`6968640`](https://github.com/dorel14/hermes-whoosh-memory/commit/6968640e2047a1bde0334d72a8a04f96594dbecc))

- **memory**: Fact consolidation (duplicates, outdated values, contradictions, summaries)
  ([`6f5c58a`](https://github.com/dorel14/hermes-whoosh-memory/commit/6f5c58a7605b3ac2b422173e7d6be027b00dfa30))

- **memory**: Facts extracted and dated from conversations
  ([`355f123`](https://github.com/dorel14/hermes-whoosh-memory/commit/355f1230ad3ac2e143d4bd9a94e928194e2c5c3b))

- **memory**: Hermes contract hooks for compression, delegation and profile rename
  ([`cb693b9`](https://github.com/dorel14/hermes-whoosh-memory/commit/cb693b9b2c8e6b525120f1368edc2005839a5137))

- **memory**: How two entities are linked, and an entity graph in the dashboard
  ([`39e5eb2`](https://github.com/dorel14/hermes-whoosh-memory/commit/39e5eb2af4558e5190709b0acbcf0d6010102aed))

- **memory**: Notes that expire (whoosh_add expires)
  ([`023a1c3`](https://github.com/dorel14/hermes-whoosh-memory/commit/023a1c394aec599f1dcf2b5e02ee783cd5169b05))

- **memory**: Optional cross-encoder reranking with whoosh-ng rerankers
  ([`3d0d105`](https://github.com/dorel14/hermes-whoosh-memory/commit/3d0d1050eaea2deec9fdd58bcf4ff4086048ea06))

- **memory**: Optional one-sentence summary of each collection document
  ([`1dd2eff`](https://github.com/dorel14/hermes-whoosh-memory/commit/1dd2effb7d206df310ffe1117f976477fbda20d3))

- **memory**: Recency and importance in ranking, and why each memory is recalled
  ([`c59b829`](https://github.com/dorel14/hermes-whoosh-memory/commit/c59b829a88309a5fd68547cb12f17ff9e49fee89))

- **memory**: Remember what the agent does (tool calls and failures)
  ([`853f4ce`](https://github.com/dorel14/hermes-whoosh-memory/commit/853f4ce92dc94d417c726008a8bc50ab2c2fe8ee))

- **memory**: Rewrite long messages into a search question for the recall
  ([`9cd95a8`](https://github.com/dorel14/hermes-whoosh-memory/commit/9cd95a86eefc636b259dffe2d141eb2127efb3ae))

- **memory**: Share collections between agents and access log
  ([`6501bb6`](https://github.com/dorel14/hermes-whoosh-memory/commit/6501bb65eb509f4fc1aeaceb1a5468525aaf413f))

- **memory**: User profile at the top of the recall in private chats
  ([`0ff3ba2`](https://github.com/dorel14/hermes-whoosh-memory/commit/0ff3ba288ceca0038f839980a8fa58197b53da6c))

- **memory**: Visual memory for photos, GIFs and videos users send
  ([`a2e0ac8`](https://github.com/dorel14/hermes-whoosh-memory/commit/a2e0ac8a6de994f36654a74cfb30b55329e9963e))

- **memory**: What was true on a date, and consolidation after N new facts
  ([`8d4149e`](https://github.com/dorel14/hermes-whoosh-memory/commit/8d4149e0fef6e764b854fc850b06ec61a88147b9))

- **memory**: Whoosh_reflect, an answer built from several memories
  ([`399fbe6`](https://github.com/dorel14/hermes-whoosh-memory/commit/399fbe69039323bdca1533360c453a59816e9b65))

- **recall**: Search by meaning with local embeddings (SPEC v0.17 phase D)
  ([`fd08e88`](https://github.com/dorel14/hermes-whoosh-memory/commit/fd08e881a1d6b7b115e967ffa78407933788eee5))

- **settings**: Hide the recall indicator by default, toggle in the dashboard
  ([`c74f34e`](https://github.com/dorel14/hermes-whoosh-memory/commit/c74f34e3d291d056957a23a2394f84818200137c))

- **settings**: Settings live only in the page tabs
  ([`8233f47`](https://github.com/dorel14/hermes-whoosh-memory/commit/8233f47dc06d0b485c70e5be4edb215959b8aadd))

- **sharing**: One what-to-whom sharing grid (shares setting)
  ([`9c2791a`](https://github.com/dorel14/hermes-whoosh-memory/commit/9c2791ab492c76e00972f45432c76e5ac3a3f8bf))

- **sharing**: Share facts and entities with other agents, by owner choice
  ([`9ca8969`](https://github.com/dorel14/hermes-whoosh-memory/commit/9ca8969f818d9c7e1f7ac0e253adbc974e21f537))

- **skills**: Recap skill for daily or weekly briefs from memory
  ([`993fc21`](https://github.com/dorel14/hermes-whoosh-memory/commit/993fc21ba4f985fe88e4c94ef52d8f4690fee3b4))


## v0.22.0 (2026-12-23)


## v0.21.0 (2026-12-23)

### Features

- **dashboard**: Show the plugin and whoosh-ng versions
  ([`13b739f`](https://github.com/dorel14/hermes-whoosh-memory/commit/13b739fa68050c8a80c87d59ccbacba7ee3ef8b5))


## v0.20.0 (2026-12-23)

### Bug Fixes

- **search**: Keep multi-word synonyms as phrases
  ([`12a40c8`](https://github.com/dorel14/hermes-whoosh-memory/commit/12a40c8a658641a9012a18b72298310ca5eb08a8))

- **search**: Stop reading "?" as a wildcard in natural-language queries
  ([`c1e3809`](https://github.com/dorel14/hermes-whoosh-memory/commit/c1e3809dc59f44b2323a6516913303468e879e40))

### Features

- **dashboard**: Blur or hide sensitive photos
  ([`5b52f06`](https://github.com/dorel14/hermes-whoosh-memory/commit/5b52f0644fb44b06842f20d05a291ff250467cec))

- **memory**: Notes while the agent works, like Hindsight Thoughts
  ([`146497b`](https://github.com/dorel14/hermes-whoosh-memory/commit/146497bc4cbb5afc98d50b4e008ff7d501c099ff))

- **memory**: Relative dates, secret masking and trust feedback
  ([`7e363c3`](https://github.com/dorel14/hermes-whoosh-memory/commit/7e363c3150f129cd5ec8ae7b134a540ff4f44893))

- **photos**: Schema contract for model-filled records (SPEC v0.17 phase E)
  ([`5d5706f`](https://github.com/dorel14/hermes-whoosh-memory/commit/5d5706fde154c72486bb1f81838530b4da370517))

- **recall**: Unified recall over memory, research and collections (SPEC v0.17 phase C)
  ([`4bb5a5a`](https://github.com/dorel14/hermes-whoosh-memory/commit/4bb5a5a2aeb9997f29bb3d5e28bbfbbbda928e0c))

- **search**: Expand queries with synonyms (SPEC v0.17 phase B)
  ([`2342696`](https://github.com/dorel14/hermes-whoosh-memory/commit/2342696ca2edeed07aeb0851eca46ea2dd781e7f))


## v0.19.1 (2026-12-23)

### Bug Fixes

- **collections**: Never index files Hermes protects
  ([`304e74a`](https://github.com/dorel14/hermes-whoosh-memory/commit/304e74af6d9a7e422b42c1f531aed8553b2693fb))


## v0.19.0 (2026-12-22)

### Bug Fixes

- **collections**: Never treat an unreadable registry as empty
  ([`0d693de`](https://github.com/dorel14/hermes-whoosh-memory/commit/0d693defc567122ee5d02fee7c60d6f625dfd465))

### Build System

- **deps**: Require whoosh-ng 7.1 and drop the VECTOR reopen workaround
  ([`20d5db6`](https://github.com/dorel14/hermes-whoosh-memory/commit/20d5db649a2cccdcc40586ed0d0a853ea3451f10))

### Features

- **collections**: Preview what each collection's index really holds
  ([`7039a5c`](https://github.com/dorel14/hermes-whoosh-memory/commit/7039a5cf29fa26da706eccac88f15ed62b8c58c3))


## v0.18.3 (2026-12-20)

### Bug Fixes

- **ui**: Use generic placeholders instead of a personal example
  ([`19b1dee`](https://github.com/dorel14/hermes-whoosh-memory/commit/19b1dee8eab832a2986850814853ce54037eb8f0))


## v0.18.2 (2026-12-20)

### Bug Fixes

- **vision**: Keep vision credentials and MCP interpolation profile-scoped
  ([`7578f78`](https://github.com/dorel14/hermes-whoosh-memory/commit/7578f7869f2893084701b8620debcfd1a96564a1))


## v0.18.1 (2026-12-18)

### Bug Fixes

- **deps**: Explain a missing whoosh-ng instead of "No module named 'whoosh'"
  ([`d66f61e`](https://github.com/dorel14/hermes-whoosh-memory/commit/d66f61e5d2699172af0b6e10da6200b3f1f12865))


## v0.18.0 (2026-12-17)

### Bug Fixes

- **recall**: Do not recall other agents' messages as the user's
  ([`de1d127`](https://github.com/dorel14/hermes-whoosh-memory/commit/de1d127cfd9f57c3b1985ced02e58266e9a7df59))

- **recall**: Stop re-injecting the current conversation, recall past turns as notes
  ([`da6d84f`](https://github.com/dorel14/hermes-whoosh-memory/commit/da6d84fd93437539ded693b9328926d592782c95))

- **schema**: No endless recursion when an answer has none of the expected fields
  ([`d0a1ea0`](https://github.com/dorel14/hermes-whoosh-memory/commit/d0a1ea0a66f30da9c76f0e14ffca2a6fd70d6eff))

### Features

- **deps**: Whoosh-ng 7.0.1 (SPEC v0.17, phase A)
  ([`2805532`](https://github.com/dorel14/hermes-whoosh-memory/commit/2805532c2788d6e186bd8a6e818ae298de7e0052))

- **skills**: Search the working folder's skills, as Hermes does
  ([`f1f583b`](https://github.com/dorel14/hermes-whoosh-memory/commit/f1f583b0f0f849e1a39e83a80d6b3d5107dd3399))


## v0.17.0 (2026-12-17)

### Features

- **memory**: Import MEMORY.md / USER.md, archive removed entries, show index size
  ([`240dded`](https://github.com/dorel14/hermes-whoosh-memory/commit/240ddedd46ca53b918bfa1bb423d1f2c03dfe30c))


## v0.16.1 (2026-12-16)

### Bug Fixes

- **templates**: Saved templates stay in the active profile, sharing is opt-in
  ([`62276c4`](https://github.com/dorel14/hermes-whoosh-memory/commit/62276c4e89f8d8c80c83cc4169168bc05f0877cb))


## v0.16.0 (2026-12-14)

### Bug Fixes

- **photos**: Default photo schema no longer invites guessing
  ([`02d169c`](https://github.com/dorel14/hermes-whoosh-memory/commit/02d169c5fa0b17ae2468086cd90d2a9cb84d4d41))

### Features

- **collections**: Schema templates, ready-made gallery and saved templates
  ([`b2a5f32`](https://github.com/dorel14/hermes-whoosh-memory/commit/b2a5f320ccbded7de0b8e3916e753546d4d45483))

- **photos**: Content level choice in the proposed photo schema
  ([`9ae1bfd`](https://github.com/dorel14/hermes-whoosh-memory/commit/9ae1bfdaa669d52ad574d064825cfd1eb83e0fa3))


## v0.15.0 (2026-12-13)

### Bug Fixes

- **ui**: Collection form no longer loses focus on every keystroke
  ([`cff6cf7`](https://github.com/dorel14/hermes-whoosh-memory/commit/cff6cf728d5321ad35dcc3af751d5aa17c852b8c))

### Features

- **collections**: Schema for every kind, records collections, schema assistant
  ([`68251eb`](https://github.com/dorel14/hermes-whoosh-memory/commit/68251eb77fae5860ca0bcb5fca577b3f7d180b20))

- **recall**: Option to hide the recall line in the chat
  ([`3f451ff`](https://github.com/dorel14/hermes-whoosh-memory/commit/3f451ff52bb264f19184a35f66c6fd9b24414e68))

- **skills**: Search follows Hermes' skill rules for the agent and channel
  ([`24028ee`](https://github.com/dorel14/hermes-whoosh-memory/commit/24028eeff7fea7b200f88d92c5c0a18e212259d9))

- **vision**: Pass the expected fields' JSON schema to the model
  ([`9d46ace`](https://github.com/dorel14/hermes-whoosh-memory/commit/9d46acee03f43f01754c5ed4ed25b02057aeb329))


## v0.14.3 (2026-12-11)

### Bug Fixes

- **ui**: Pick the agent on the Webapp / Desktop page
  ([`b8af10c`](https://github.com/dorel14/hermes-whoosh-memory/commit/b8af10ce5fbb97b65946304a789f427e07bf4d81))


## v0.14.2 (2026-12-11)

### Bug Fixes

- **vision**: Offer every MCP server declared in Hermes, stdio and OAuth included
  ([`7eda4e3`](https://github.com/dorel14/hermes-whoosh-memory/commit/7eda4e3e455345db1a2a614a9b83bdf4d70e4980))


## v0.14.1 (2026-12-11)

### Bug Fixes

- **vision**: Never follow redirects with credentials, confine vision test paths
  ([`38464b4`](https://github.com/dorel14/hermes-whoosh-memory/commit/38464b4810d464b304b0ad92b36ed7ef037b3c2d))


## v0.14.0 (2026-12-10)

### Bug Fixes

- **dashboard**: Build the skills index without waiting for a conversation
  ([`0592907`](https://github.com/dorel14/hermes-whoosh-memory/commit/05929073d8ff16d71d3f1515f37897d03853cec4))

- **ui**: Settings Cancel and Save only act when something changed
  ([`a3a7581`](https://github.com/dorel14/hermes-whoosh-memory/commit/a3a7581cf8b7f254b8810d3b21800c36483a880c))

- **ui**: Settings Cancel and Save only act when something changed
  ([`a8f208e`](https://github.com/dorel14/hermes-whoosh-memory/commit/a8f208eae51e78183fd26b84697052f82f06cd2f))

### Documentation

- Languages, vision form and veille schema
  ([`807f234`](https://github.com/dorel14/hermes-whoosh-memory/commit/807f2348f64bfb78b833e5a1e282d678b444c87c))

### Features

- Native settings, simpler vision form, veille schema and English UI
  ([`8dac410`](https://github.com/dorel14/hermes-whoosh-memory/commit/8dac410a34fd359ce587fcd393201d570f4fbdd2))


## v0.13.0 (2026-12-09)

### Bug Fixes

- **dashboard**: Keep the request profile in background scans
  ([`bc986be`](https://github.com/dorel14/hermes-whoosh-memory/commit/bc986be88c823c68034a9109af7ee1fa6c49ca94))

### Documentation

- Webapp and Desktop interface
  ([`aaff61c`](https://github.com/dorel14/hermes-whoosh-memory/commit/aaff61c0d0e6065025b7cf54c20af24210c6bf19))

### Features

- Webapp and Hermes Desktop page
  ([`63426ad`](https://github.com/dorel14/hermes-whoosh-memory/commit/63426ad4436ce5c22726b25c41f62f387f7cf1d1))


## v0.12.0 (2026-12-08)

### Features

- Veille as a collection kind and plugin settings in the dashboard tab
  ([`7776d95`](https://github.com/dorel14/hermes-whoosh-memory/commit/7776d952dc40c8d44562a0fca95763949ab42d07))


## v0.11.2 (2026-12-08)

### Bug Fixes

- Catalog readiness (credentials, declared tools, disclosure)
  ([`90b84c8`](https://github.com/dorel14/hermes-whoosh-memory/commit/90b84c85eb7fa940d42c4c698b03d9a27425877f))

- **codemode**: Find codemode by manifest name and install directory
  ([`54067d2`](https://github.com/dorel14/hermes-whoosh-memory/commit/54067d2dc527b3a556516daf2acd24f80a844cd0))


## v0.11.1 (2026-12-07)

### Bug Fixes

- Use public Hermes surfaces only (catalog rule 9)
  ([`d2c8ef2`](https://github.com/dorel14/hermes-whoosh-memory/commit/d2c8ef2f02b602cfd02225e6da580129e23a16b1))
