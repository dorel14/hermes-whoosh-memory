---
name: diagnostic
description: "Check whoosh-memory's state (indexes, degraded mode, progress) and set up or troubleshoot the vision model used for photos."
version: 0.14.2
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Diagnostics, Vision, Configuration]
    related_skills: [whoosh-memory:photos, whoosh-memory:memoire]
---

# Diagnostics and configuration

## Memory state

`whoosh_stats` gives the engine in use and the number of documents per type.

- `backend: bm25_pure` (or a degraded-mode note): the whoosh-ng library is not loaded in the
  gateway's environment. Do not install it yourself with pip in Hermes' environment: tell the admin,
  who must disable then re-enable the plugin, or run `hermes pm repair`, then restart the gateway.
- The `whoosh_*` tools only exist if the `memory` toolset is enabled and `memory.provider` is
  `whoosh-memory` for this profile. If they are missing, say so rather than reading the indexes by
  hand.
- Indexing progress (skills, collections, photos) and index sizes are shown on the **Whoosh Memory**
  page (sidebar of the Webapp or Hermes Desktop, or the "Plugins" section of the legacy dashboard).
  Opening the page also updates the skills index.
- Tools missing in a chat (Telegram…): by default (`tools_profile = compact`), the diagnostic tools
  (`whoosh_vision_test`, `whoosh_vision_mcp_list`, `whoosh_reindex`) are only offered in local
  sessions (CLI, TUI, desktop) and `whoosh_veille_add` only in cron, sub-agents or local sessions.
  `diagnostic_tools = always` or `tools_profile = full` makes them visible everywhere.
- `whoosh_stats` contains `codemode`: `enabled`, `restart_required` (codemode enabled but not loaded
  yet: Hermes must be restarted), missing tools (`missing`) and, if codemode is absent, what
  installing it would bring (`hint`) — pass it on to the admin, do not install it yourself.

## Vision model

The backend is set in **Settings › Plugins › Whoosh Memory** (Webapp, Hermes Desktop) or in the
**Settings** section of the legacy dashboard tab (`vision_backend`): `hermes` (Hermes' vision
model), `mcp` (MCP server, e.g. moondream) or `openai` (OpenAI-compatible API), `none` to disable.

1. **Test**: `whoosh_vision_test(path="/absolute/path/photo.jpg")` returns the description or an
   explicit error.
2. **MCP server**:
   - `whoosh_vision_mcp_list()` lists the MCP servers declared in Hermes;
     `whoosh_vision_mcp_list(server="linas-vision")` lists its tools and their parameters.
   - Settings: `vision_mcp_server` (any server declared in Hermes, HTTP or stdio: Hermes' open
     connection is reused, otherwise the plugin connects with the declared URL and headers or runs
     the declared command; OAuth servers only through Hermes' connection; nothing to enter again), `vision_mcp_tool` (tool that describes the image), `vision_mcp_image_arg`
     (parameter that receives the image), `vision_mcp_image_mode` (`base64`, `data_url`, `path` or
     `url`), `vision_mcp_prompt_arg` (parameter that receives the instructions, e.g. `question`;
     empty = no instructions sent), `vision_mcp_prompt` (default instructions).
   - If the server runs on another machine and receives paths, `vision_mcp_path_map` maps the
     folders.
3. **Common errors**: 401/403 → token or authentication header; timeout → raise `vision_timeout` or
   use smaller batches; "unknown tool" → check `vision_mcp_tool` with
   `whoosh_vision_mcp_list(server=…)`; empty answer → the tool did not receive the image (parameter
   or mode).
4. **Description language**: `photos_language` (`auto` = Hermes' language, or a language name such
   as `German`). Descriptions already cached are kept.

Do not change the configuration yourself without approval: suggest the values to set in the
interface (Settings › Plugins › Whoosh Memory; API keys are stored there in the profile's `.env`).
