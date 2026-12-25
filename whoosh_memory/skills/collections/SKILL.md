---
name: collections
description: "Create and fill whoosh-memory indexes dedicated to specific content (file folders, notes produced by the agent), then search them."
version: 0.22.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Search, Index, Documents]
    related_skills: [whoosh-memory:photos, whoosh-memory:memoire, whoosh-memory:veille]
---

# whoosh-memory collections

A **collection** is an index dedicated to specific content: a client's documentation, the contracts
of a folder, notes on a topic… It has a name, a description (which tells you when to search it),
sources (folders or files) and filters. There are four kinds: `files` (default), `photos` (described
by a vision model, skill `whoosh-memory:photos`), `veille` (web research saved by the agent, skill
`whoosh-memory:veille`) and `records` (entries you fill, no source folder: contacts, books, recipes,
equipment…). Every kind can have a **schema** of extra fields, on top of its base fields.

## When to use it

- You are asked to "index", "make searchable" or "remember" a specific folder or set of files.
- You need information from an already indexed body of content: search first with
  `whoosh_collection_search`, before re-reading the files one by one.
- You produce reusable content (summary, procedure, report) that must be findable later: put it in a
  collection with `whoosh_collection_add`.

## Procedure

1. **List what exists**: `whoosh_collections(action="list")`. Reuse an existing collection when its
   purpose fits, rather than creating a new one.
2. **Create**: `whoosh_collections(action="create", name="client-acme", description="ACME client
   documentation and exchanges: contracts, meeting notes, procedures", paths=["/opt/data/docs/acme"],
   extensions=[".pdf", ".docx", ".md"], exclude=["archives/*"])`.
   - Name: lowercase letters, digits, `-` or `_`, 2 to 40 characters.
   - The description must say **what** and **when**: it is what the next agent reads before searching.
   - Paths must be under an allowed root (`collections_allowed_roots`); with Docker, a host folder
     must first be mounted in the container.
3. **Index**: `whoosh_collections(action="index", name="client-acme")`. Indexing is incremental:
   only new or changed files are processed again. `full=true` rebuilds everything.
4. **Check**: `whoosh_collections(action="list")` shows the number of documents and the last scan
   (indexed files, errors, empty files). `whoosh_collections(action="check", name=...)` shows what
   the index really holds: value counts per field, empty fields, entries off the schema (empty
   required field, value outside the choices, "undetermined") with a few examples, and failed photo
   descriptions. Use it when the user asks whether a collection was indexed correctly.
5. **Search**: `whoosh_collection_search(query="late payment penalties", collections=["client-acme"])`.
   Without `collections`, the search covers every accessible collection.

## Schemas and records

- `whoosh_collections(action="types")` returns each kind, its base fields and a proposed schema. Start
  from it and adapt it to the request; ask the user which fields matter when it is not obvious.
- Schema format: `{"fields": [{"name": "status", "type": "choice", "values": ["to do", "done"],
  "description": "hint for whoever fills it", "required": true}]}`. Types: `text`, `choice`,
  `keywords`, `number`, `date` (YYYY-MM-DD), `embedding` (search by meaning on `source` fields:
  recorded, not computed yet).
- Who fills the extra fields: photos → the vision model; files → document metadata (YAML header,
  PDF or Word properties); veille → you, with `whoosh_veille_add(fields=...)`; records → you, with
  `whoosh_collection_add(collection=..., title=..., fields={...}, path="stable-key")`.
- Values are checked. An error lists the expected fields: fix the values and send again. The same
  `path` replaces an entry (use it to update a record).
- Templates: `whoosh_collections(action="templates", kind="records")` lists the proposed schema,
  ready-made templates (contacts, reading list, recipes, equipment, meeting notes, tech watch,
  memories) and the user's saved ones. Create from one with `template="builtin:contacts"` (schema
  omitted), adapting it if asked. When the user is happy with a schema, offer to keep it:
  `action="save_template", name=<collection>, title="..."` (kept for this agent; `scope="shared"`
  offers it to every agent, admin only and when the user turned template sharing on).
- `action="list"` shows each collection's `fields`: read them before adding or filtering.
- Filter with `where`: `whoosh_collection_search(collections=["books"], where={"status": "done",
  "read_on": "2026-11"})` (`query` optional).
- `action="update", schema=...`: adding fields is fine; changing a field's type is refused.

## Photo and video collections

For images, GIFs and videos described by a vision model (chosen fields, batch descriptions, `where`
filters), follow the skill `whoosh-memory:photos`.

## Collections shared by another agent

Another agent (Hermes profile) can share some of its collections with you. They appear in
`whoosh_collections(action="list")` as `agent/collection` (for example `default/recipes`) with
`read_only: true` and `shared_from`.

- Search them like your own: `whoosh_collection_search(query="...", collections=["default/recipes"])`
  or without `collections` (all collections, shared ones included). Each result says which agent it
  comes from: say it when you use it.
- They are read-only: no `whoosh_collection_add`, no change. Ask the owner (or its admin) instead.
- Each access is written in the owner's access log. What is shared, and with whom, is decided in
  the owner's dashboard, never by you.

## Rules

- Creating, changing or reindexing a collection, or adding content to it, requires an **admin** (user
  listed in `admin_user_ids`, or a local CLI, TUI or desktop session) or an **allowed agent** (context
  listed in `collections_manager_contexts`, by default `cron` and `subagent`). Deleting a collection
  (`action="drop"`, with `confirm` equal to the name) is reserved to admins.
- Sensitive files (`.env`, keys, `auth.json`, `credentials*`…) are never indexed.
- A `private=true` collection is only visible to admins and allowed agents.
- `recall=true` brings the collection up automatically before each turn: keep it for short,
  often-useful content, otherwise the context fills up for nothing.
- With the `collection_summaries` setting on (off by default), each document of a local collection
  gets a one-sentence summary written in the background by Hermes' auxiliary model. Search results
  then carry a `summary` field and the automatic recall shows it instead of the snippet: read it
  first, and open the document with `whoosh_open` only when the summary says it is relevant.
- For regular reindexing, create a cron job that calls `whoosh_collections(action="index", name=...)`
  (with the `memory` toolset enabled).
