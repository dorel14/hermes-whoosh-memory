## whoosh-memory installed

Local memory for the agent (conversations, skills, research, collections of files and photos), on
whoosh-ng. The interface follows Hermes' language (English or French).

**To use it in this profile**

1. `hermes plugins enable whoosh-memory`
2. `hermes config set memory.provider whoosh-memory`
3. Restart the gateway (`hermes gateway restart`).
4. Interface: in the Webapp or Hermes Desktop, turn on the plugin's interface in
   **Capabilities › Plugins**; the **Whoosh Memory** button appears in the sidebar and its settings
   in **Settings › Plugins**. Opening the page builds the skills index. With the legacy dashboard,
   the tab appears in the "Plugins" section after
   `curl http://127.0.0.1:9119/api/dashboard/plugins/rescan`.

The `memory` toolset must be enabled for the agent to get the `whoosh_*` tools.

**Code mode (optional, recommended)**

If the **codemode** plugin is enabled, whoosh-memory detects it at startup and adds its search tools
(`wm_skill_search`, `wm_collection_search`, `wm_veille_search`, `wm_veille_add`): the agent can then
chain MCP calls and searches in a single script and return only the result (fewer tokens and round
trips).

Without codemode, everything works as usual. To add it:
`hermes plugins install junbo-hh/hermes-codemode --enable`, then restart Hermes.
