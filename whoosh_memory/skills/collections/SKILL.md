---
name: collections
description: "Create and fill whoosh-memory indexes dedicated to specific content (file folders, notes produced by the agent), then search them."
version: 0.14.0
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
sources (folders or files) and filters. There are three kinds: `files` (default), `photos` (described
by a vision model, skill `whoosh-memory:photos`) and `veille` (web research saved by the agent, skill
`whoosh-memory:veille`).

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
   (indexed files, errors, empty files).
5. **Search**: `whoosh_collection_search(query="late payment penalties", collections=["client-acme"])`.
   Without `collections`, the search covers every accessible collection.

## Photo collections

For images described by a vision model (chosen fields, batch descriptions, `where` filters), follow
the skill `whoosh-memory:photos`.

## Rules

- Creating, changing or reindexing a collection, or adding content to it, requires an **admin** (user
  listed in `admin_user_ids`, or a local CLI, TUI or desktop session) or an **allowed agent** (context
  listed in `collections_manager_contexts`, by default `cron` and `subagent`). Deleting a collection
  (`action="drop"`, with `confirm` equal to the name) is reserved to admins.
- Sensitive files (`.env`, keys, `auth.json`, `credentials*`…) are never indexed.
- A `private=true` collection is only visible to admins and allowed agents.
- `recall=true` brings the collection up automatically before each turn: keep it for short,
  often-useful content, otherwise the context fills up for nothing.
- For regular reindexing, create a cron job that calls `whoosh_collections(action="index", name=...)`
  (with the `memory` toolset enabled).
