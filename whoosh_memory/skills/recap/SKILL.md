---
name: recap
description: "Write a daily or weekly brief from whoosh-memory: what was decided, what changed, open commitments, tool failures to fix, and how to schedule it as a Hermes cron job."
version: 0.23.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Summary, Brief, Cron]
    related_skills: [whoosh-memory:faits, whoosh-memory:memoire]
---

# Daily or weekly brief from memory

Use this when the user asks for a recap ("what happened this week?", "my morning brief"), or when a
scheduled job runs this skill. The brief is built from what the memory already holds, so it costs
a few searches and, if available, one synthesis call.

## Procedure

1. **Period.** Default: since the last brief, or the last 24 hours (7 days for a weekly brief).
   The plugin understands "yesterday", "this week" and "last week" in queries; you can also pass
   `since` / `until` to `whoosh_search`.
2. **Decisions and changes.** `whoosh_facts(action="list")` lists the most recent active facts
   (each has a date). Keep those recorded in the period. For a value that changed, `history` gives
   the old one: write "X changed from A to B".
3. **Open commitments.** Facts of kind `commitment` or `goal` with a date ahead, or without a date,
   that no later fact closes. List them with their due date.
4. **To review.** Facts marked "à revoir" (contradictions found by the consolidation): ask the
   user which value is right.
5. **Tool failures.** `whoosh_search(query="échec", since=...)` finds "Échec d'outil" memories
   of the period. List the ones that were not solved later in the same conversation.
6. **Synthesis (optional).** If `whoosh_reflect` is in your tools, ask it one question for the
   period ("What was decided and what is still open since <date>?") and use its answer and
   sources. Otherwise write the brief yourself from the steps above.
7. **Write the brief** in the user's language: 5 to 10 lines, grouped as *Decided*, *Changed*,
   *Open*, *To check*. Cite dates and conversations, and mark what is inferred.

## Schedule it (Hermes cron)

Ask the user for the time, then create the job, for example every weekday at 8:00:

```bash
hermes cron create "0 8 * * 1-5" "Write my morning brief with the skill whoosh-memory:recap"
```

or from a chat with `cronjob_manage(action="create", schedule="0 8 * * 1-5", prompt=...)`. A
cron job only has read-only toolsets by default: it needs the **memory** toolset to reach the
plugin's tools (pass `enabled_toolsets` including `memory`, or enable it for the cron platform
with `hermes tools`). Hermes then asks the user to approve the job.

## Rules

- In a scheduled run, the brief is delivered where the job says (by default the user's own
  chat). Never include what was said in a group in a private brief, or the reverse: the plugin
  already filters by conversation; do not work around it.
- Do not store the brief itself as a note, unless the user asks: it would come back in every
  recall.
