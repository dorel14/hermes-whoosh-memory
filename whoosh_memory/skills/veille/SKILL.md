---
name: veille
description: "Save research sources (articles, announcements, trends) in whoosh-memory research (veille) collections, typically from a cron job, and find them by topic or date."
version: 0.22.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Research, Trends, Cron]
    related_skills: [whoosh-memory:memoire, whoosh-memory:collections, whoosh-memory:code-mode]
---

# Research (veille)

Research is a collection kind (`kind="veille"`; "veille" is French for technology watch). Each
research collection keeps one entry per URL: title, summary, key points, topics, publication date.
Recent entries rank higher in searches, and the most relevant ones can be injected before turns (the
collection's `prefetch` setting). Entries that are too old are purged (`max_age_days`).

## Choose or create the collection

- `whoosh_collections(action="list")` shows the research collections (`kind: veille`).
- Several topics? One collection per topic:
  `whoosh_collections(action="create", name="research-ai", kind="veille", description="Local AI",
  settings={"half_life_days": 14, "prefetch": true})` (admin or allowed agent).
- Without a collection given, the entry goes into the only research collection; if there are
  several, pass `collection=…`.

## Save (research agent, often in cron)

For each source you keep:

```
whoosh_veille_add(url="https://…", title="…",
  summary="2 to 5 sentences in your own words",
  key_points=["fact 1", "fact 2"], topics=["ai", "raspberry"],
  published_at="2026-12-05", lang="en",
  collection="research-ai")
```

- Summarize, do not copy the article; no long quotes. Write the summary in the language the user
  reads.
- `topics`: a few short, stable topics (always the same words from one run to the next), lowercase;
  they are the search filters.
- `published_at`: the source's publication date, not today's date, when known.
- Sending the same URL again updates the entry and increases its mention counter: it is a trend
  signal, no need to check for duplicates first.
- If the collection has extra fields (`whoosh_collections(action="list")`, key `fields`), fill them
  with `fields={...}` (e.g. `{"source_type": "article", "relevance": "high"}`); values outside a
  choice list are refused with the list of expected values. They can be filtered with
  `whoosh_collection_search(where=...)`.
- Before adding, `whoosh_veille_search(query=…, since_days=7)` avoids summarizing the same story twice
  under different URLs; in that case, enrich the existing entry (same URL) instead.

A typical cron job: "Look for this week's news on <topics>, keep the 5 to 10 most useful sources and
save each one with whoosh_veille_add." The `memory` toolset must be enabled for the job.

With the codemode plugin, save all of a run's sources in one script with `wm_veille_add` (skill
`whoosh-memory:code-mode`): one call instead of one per source.

## Find

- `whoosh_veille_search(query="lightweight vision models", since_days=30)`.
- Without `query`: the most recent entries, filterable by `topics=["ai"]` and `since_days`.
- For a summary ("what's new on…"), group by topic, point out the stories mentioned several times
  (counter) and give each source's URL.
