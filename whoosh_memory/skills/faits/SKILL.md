---
name: faits
description: "Use the facts, entities and synthesis of whoosh-memory: what is known now, its history, who or what is related, and answers built from several memories."
version: 0.22.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Facts, Knowledge Graph, Synthesis]
    related_skills: [whoosh-memory:memoire, whoosh-memory:collections]
---

# Facts, entities and synthesis (whoosh-memory)

At the end of a conversation, the plugin can extract **durable facts**: preferences, decisions,
commitments, facts about projects and people. Each fact has a subject, an attribute, a date and
its source turns. A newer value **replaces** an older one, and the old one stays in the history.
It can also record the **entities** named (people, projects, places, tools) and how they relate.
Facts, summaries and entities are memories like the others: the recalled block and `whoosh_search`
already find them.

Which tools you have depends on the settings: `whoosh_facts` needs "Facts learned from
conversations", `whoosh_entities` needs "Entities and relations", and `whoosh_reflect` needs the
"Synthesis tool". A tool that is not in your list is turned off: do not mention it.

## Current value and history: `whoosh_facts`

- `whoosh_facts(action="list", query="whoosh-ng")` lists the active facts whose text, subject or
  attribute contain those words. Without `query`, it lists the most recent ones.
- `whoosh_facts(action="history", id="fact:…")` (or `subject` and `attribute`) shows how a value
  changed (dates, replaced values). Use it for "what was it before?" or "since when?".
- `whoosh_facts(action="at", subject="user", date="2026-03-01")` gives what was true on that day,
  one value per attribute (`attribute` to narrow it). Use it for "where did I live in March?".
- `whoosh_facts(action="retract", id="fact:…")` removes a **wrong** fact, when the user says so.
  The fact stays out of the recall; its source turns are not deleted (use `whoosh_forget` for that).
- A fact marked "(supposé)" was inferred, not stated: say so if you rely on it.
- A fact marked "à revoir: …" contradicts another one. The plugin does not decide which is right:
  ask the user, then retract the wrong one.
- A **summary** (title "Résumé · subject") condenses several facts about one subject. It is redone
  every day and cites the facts it uses.

## Who and what is related: `whoosh_entities`

- `whoosh_entities(action="list", query="lina")` or `type="person"` (person, project,
  organization, place, tool, topic, other) finds known entities.
- `whoosh_entities(action="show", name="whoosh-ng")` gives an entity, its aliases, its relations
  ("Lina works on whoosh-ng") and the facts about it. A name or an alias both work.
- `whoosh_entities(action="path", name="Lina", to="Hermes")` tells how two entities are linked
  (up to three relations, for example "Lina works on whoosh-ng ; whoosh-ng is used by Hermes").
- `whoosh_entities(action="delete", id="entity:…")` removes a wrong entity and its relations, when
  the user asks.

## Facts and entities shared by another agent

Another agent (Hermes profile) may share its facts and entities with you, if its owner chose to.
They show up in `whoosh_facts` and `whoosh_entities` with an `agent` field and an id written
`agent/…` (e.g. `default/fact:…`).

- They are **read-only**: `retract` and `delete` refuse them. If one looks wrong, tell the user
  that it comes from the other agent's memory.
- `history` and `at` accept their `agent/…` id. `path` only links entities from the same memory.
- Say where a shared fact comes from ("from Lina's memory") rather than presenting it as
  something the user told you.

## An answer from several memories: `whoosh_reflect`

Use it when the answer needs **several** memories put together: what changed over time, what was
decided and why, a timeline, a comparison. For a single fact, `whoosh_search` is cheaper.

- `whoosh_reflect(question="How did the NAS setup change this year?")`. Optional: `sources=["memory"]`
  or collection names.
- The answer comes with `confidence` (high, medium, low, none), the `sources` used (ids and
  excerpts) and `gaps` (what is missing). Each call costs one request to the auxiliary model.
- Give the answer with its sources (dates, conversations). With `confidence="none"` or a gap that
  matters, say what you do not know rather than guessing.

## Rules

- The same privacy rules as the rest of the memory apply: in a group you only see what was said in
  that group; in private, a non-admin user only sees their own facts.
- Never present an inferred fact or a summary as something the user said.
