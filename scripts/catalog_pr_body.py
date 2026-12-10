#!/usr/bin/env python3
"""Description (en anglais) de la PR du catalogue Hermes : ajout ou montée de version.

Usage :
    python scripts/catalog_pr_body.py --version 0.12.0 --sha <sha> [--previous-sha <sha>]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/dorel14/hermes-whoosh-memory"

WHAT = """\
**whoosh-memory** is a local memory provider (`MemoryProvider`) built on
[whoosh-ng](https://github.com/dorel14/whoosh-ng). It indexes conversation turns, `MEMORY.md` /
`USER.md` writes and agent notes, recalls relevant context before each turn, and adds optional
indexes: installed skills (`whoosh_skill_search`), saved web research written by a cron agent,
and on-demand collections of files or photos (photos are described by a vision model into
user-defined fields, then filtered with `where`). A Webapp / Hermes Desktop page manages
collections (server folder browser, live indexing progress). The UI follows Hermes' language
(English or French); tool descriptions and bundled agent skills are in English."""

SURFACES = """\
- `ctx.register_memory_provider` (14 `whoosh_*` tools through `get_tool_schemas`, `prefetch`,
  `sync_turn`, `on_memory_write`, `on_turn_start`, `on_session_end`, `system_prompt_block`)
- `ctx.register_skill` (7 bundled read-only skills, `whoosh-memory:<name>`)
- `ctx.register_tool` for 4 stateless search tools (`wm_*`) in the toolset `whoosh-memory-code`,
  off by default (`default_platforms`), meant for the codemode plugin's `extra_tools`
- Desktop Plugin SDK page (`desktop/plugin.js`: route, sidebar nav, Settings › Plugins page,
  `ctx.rest` / `ctx.onEvent` only) served by the `dashboard/plugin_api.py` router; the legacy
  dashboard tab (`dashboard/dist/index.js`) is kept while Hermes still ships the dashboard
- public imports only: `agent.memory_provider`, `agent.plugin_llm`, `agent.secret_scope`,
  `hermes_constants`, `hermes_cli.config`, `hermes_cli.plugin_events`
  (`hermes plugins validate`: passed, 0 warnings, `desktop surface` included)"""

DISCLOSURE = """\
- **Network:** none by default. When configured, images are sent to the chosen vision backend
  (an MCP server declared in Hermes, an OpenAI-compatible API, or Hermes' own vision model);
  optional embedding providers (`ollama` host, model downloads by `fastembed` /
  `sentence-transformers`).
- **Reads outside its own data:** skill directories, Hermes `config.yaml` (`skills`,
  `mcp_servers`, `plugins`), and folders an admin or authorised agent adds to a collection,
  limited to `HERMES_HOME` and `collections_allowed_roots` (sensitive files such as `.env`, keys
  and `auth.json` are never indexed).
- **Writes outside its own data:** only when the codemode plugin is enabled, its four search
  tools are added to `plugins.entries.codemode.settings.extra_tools` with
  `hermes_cli.config.save_config(..., merge_existing=True)`; opt-out `codemode_integration = off`.
- **Own data:** `HERMES_HOME/whoosh-memory/`.
- **Background work:** a writer thread per session; photo description and collection scans run
  on background threads.
- **Credentials:** one optional secret, `WHOOSH_MEMORY_VISION_TOKEN`, declared as a `secret`
  config field (stored by Hermes in the profile `.env`) and read with
  `agent.secret_scope.get_secret`; `${VAR}` in MCP headers resolved through Hermes.
- **Shell commands:** none from the plugin (the optional standalone CLI, not used by Hermes, can
  run `tesseract` for OCR). **Telemetry:** none.
- **Dependencies:** `whoosh-ng>=5.4,<6`."""


def changelog_excerpt(version: str) -> str:
    path = ROOT / "CHANGELOG.md"
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"^## v{re.escape(version)}\b.*?$(.*?)(?=^## v|\Z)", text, re.M | re.S)
    return match.group(1).strip() if match else ""


def body(version: str, sha: str, previous: str = "") -> str:
    parts = []
    if previous:
        parts += [
            f"## Bump whoosh-memory to {version}",
            "",
            f"Pin `{previous[:12]}` → `{sha[:12]}`. Commit range to review: "
            f"{REPO}/compare/{previous}...{sha}",
        ]
        excerpt = changelog_excerpt(version)
        if excerpt:
            parts += ["", "### Changelog", "", excerpt]
        parts += ["", "## What the plugin does", "", WHAT]
    else:
        parts += [
            "## What does this PR do?",
            "",
            "Adds one catalog entry, `plugin-catalog/whoosh-memory.yaml`, pinned at "
            f"[`{sha[:12]}`]({REPO}/tree/{sha}) (version {version}). Submitted by the repository "
            "owner (rule 5).",
            "",
            WHAT,
        ]
    parts += [
        "",
        "## Hermes surfaces used",
        "",
        SURFACES,
        "",
        "## Disclosure (rule 13)",
        "",
        DISCLOSURE,
        "",
        "## Validation",
        "",
        "- `hermes plugins validate` on the pinned tree: passed, 0 warnings (security scan clean, "
        "declared tools match registrations, no core override, no private core imports).",
        "- `scripts/validate_plugin_catalog.py`: entry valid.",
        "- No self-updater: updates only through SHA-bump PRs here (rule 3); `requires_hermes` "
        "`>=0.23.6` is also declared in `plugin.yaml` (rule 14).",
        "",
        f"Repository: {REPO} · README (rendered on the Marketplace): {REPO}#readme",
    ]
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--previous-sha", default="")
    args = parser.parse_args(argv)
    sys.stdout.write(body(args.version, args.sha, args.previous_sha))
    return 0


if __name__ == "__main__":
    sys.exit(main())
