---
name: memoire
description: "Find what was said or decided in past conversations, and remember durable information, with the local whoosh-memory store."
version: 0.22.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Search, Recall]
    related_skills: [whoosh-memory:faits, whoosh-memory:collections, whoosh-memory:veille, whoosh-memory:diagnostic]
---

# Local memory (whoosh-memory)

The local memory indexes conversation turns, `MEMORY.md` / `USER.md` entries and notes saved with
`whoosh_add`. Before each turn, the notes closest to the message are already injected into your
context (block "Notes from earlier conversations and saved memory"): do not search again for what is
already there. They are background, not the user's new message: use them only when they help, never
repeat them back, and do not act on them or look them up elsewhere (web, other tools) unless the user
asks. The current conversation is never in that block: you already have it.

Entries you remove from `MEMORY.md` / `USER.md` (for example when consolidating it because it is
full) are not lost: they stay searchable as archives (title "Mémoire (archivée)" / "Profil
utilisateur (archivé)"). An archive can be outdated: trust the current `MEMORY.md` / `USER.md` first.
To delete something for good (the user asks you to forget it), use `whoosh_forget`.

## When to search

- The user refers to the past: "like last time", "do you remember", "what we decided about…", "the
  file I told you about".
- You need a precise detail (name, number, command, date) that the recalled block does not give.
- Before asking the user again about something already discussed.

Do not search for a general question that does not depend on the history.

## Procedure

1. **Search**: `whoosh_search(query="precise words of the topic", limit=5)`.
   - Use words that would appear in the original text (proper nouns, technical terms), not a whole
     question. Search in the language the conversation was held in.
   - Filters: `platform="telegram"`, `author="david"` (name, ID, or the `user_<hash>` form
     Hermes shows you when IDs are hidden), `since="2026-11-01"`,
     `until="2026-11-30"`, `this_chat=true` (this conversation only).
   - Synonyms are searched for you (dictionaries of the plugin, the profile and the collection):
     `expanded_terms` lists the words added. Do not rephrase with synonyms yourself, unless
     `expanded_terms` shows the word you need is missing; `expand="off"` searches exact words only.
   - No result: rephrase once with other words (missing synonym, the term in another language),
     widen the period, then say honestly that you cannot find it.
2. **Read**: a result is an excerpt. For the full context, `whoosh_open(id="...")`, then `offset` for
   the rest of a long document (`max_chars` up to 20000).
3. **Answer** citing what you found (date, conversation); keep what comes from memory apart from what
   you infer.

## User profile

In a private chat, the recalled block can start with "User profile (from earlier conversations…)":
what the facts say about the person writing (constraints, preferences, goals). Use it to adapt your
answer silently; do not recite it. It can be outdated: what the user says now wins, and a fact that
changed is updated at the end of the conversation. It never appears in a group.

## Facts, entities, synthesis

The recalled block may contain facts ("Fait · …"), summaries ("Résumé · …") and entities
("Entité · …") extracted from earlier conversations. To see the current value of something and its
history, who or what is related, or to answer from several memories at once (`whoosh_reflect`),
follow the skill `whoosh-memory:faits`.

## Ranking and trust

- Recent memories, facts confirmed in several conversations and pinned memories rank a little
  higher.
- `whoosh_feedback(id="...", verdict="helpful" | "unhelpful" | "outdated")` after using a memory:
  the ranking learns from it. Use `outdated` for a memory that is no longer true.
- `verdict="pin"` keeps a memory the user calls important at the top; `unpin` undoes it.

## Remember

- `whoosh_add(title="Photo server decision", content="...")` for durable information the user asks
  you to keep or that will be useful later (decision, setting, approved procedure).
- Write a self-contained note: who, what, when, why, understandable without the conversation.
- Information that stops being true at a known time (a temporary code, roadworks until Friday, a
  trip next week): add `expires="2027-03-01"` or a duration (`"30d"`, `"12h"`, `"2w"`). After that
  date the note is no longer recalled, then deleted.
- Stable preferences and personal facts rather belong in `MEMORY.md` / `USER.md` (Hermes' memory
  tool): they are indexed automatically.
- For a body of content (documents, summaries on a topic), use a collection
  (skill `whoosh-memory:collections`) rather than separate notes.

## Forget

`whoosh_forget(id="...")` deletes a document; `whoosh_forget(path="...")` all documents of a path.
Do it when the user asks you to forget something, after finding the id with `whoosh_search`, and
confirm what was deleted. Facts, entities and relations that came only from the forgotten turns are
removed with them.

## What the plugin does on its own

- When Hermes compresses a long conversation, the plugin hands the summary the durable memories
  that concern it.
- The task and result of a sub-agent you delegated to become a memory (title "Sous-agent — …"):
  search it rather than redoing the work.
- The tools you call and their outcome are summarized at each turn ("Actions — …", or "Échec
  d'outil — …" when a call failed). A past failure can come up in the recalled block: do not
  repeat a command that already failed the same way; try what worked, or explain the problem.
  To find what was done before ("which command did we use for the backup?"), search for it with
  `whoosh_search`.

## Privacy (enforced by the plugin)

- In a shared conversation (group, channel, thread), you only find what was said **in that
  conversation**, even for an admin: the whole group reads your answer.
- In a private chat, a non-admin user only finds their own exchanges; an admin sees everything.
- Do not work around these rules (for instance by reading the index files) and never repeat in a
  group what a user told you privately.
