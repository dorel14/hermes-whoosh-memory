---
name: recherche-skills
description: "Find the skill and section that answer a need (procedure, command, example) by searching the skills index instead of reading files one by one."
version: 0.20.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Skills, Search]
    related_skills: []
---

# Searching skills

whoosh-memory indexes the content of every installed skill: description, each section of
`SKILL.md` and attached files (scripts, references). Searching the index is much faster and uses far
less context than opening the files.

## Procedure

1. `whoosh_skill_search(query="create a pull request", limit=5)`; option `category="devops"` (the
   skill's parent folder).
2. The result gives the skill name, the section and an excerpt. Load the chosen skill with
   `skill_view(name="…")` and follow its procedure; for a multi-step task, the excerpt is not enough.
3. Nothing relevant: rephrase with words the skill's author would have used (tool name, command),
   then do without a skill.

## Index

- The index updates itself: at the start of each conversation, before a search when a skill changed
  (checked at most every 5 s), and when the Whoosh Memory page is opened (Webapp, Hermes Desktop),
  which also shows the progress.
- After installing many skills, or if a recent skill is not found: `whoosh_reindex(target="skills")`,
  or `full=true` to rebuild everything.
- Results follow Hermes' rules for this agent and channel: disabled skills (including for this
  channel), skills for another OS and skills reserved to other channels are left out.
- `source: project` marks a skill of this conversation's working folder (an approved project); it
  only applies to that project. `source: profile` is one of your own skills.
- A result may carry `conditions` (toolsets or tools the skill needs, or that make it a fallback):
  skip that skill if you do not have those tools, or if the primary tool is available.
