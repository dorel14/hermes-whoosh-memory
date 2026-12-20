---
name: code-mode
description: "Save tokens: batch MCP calls and whoosh-memory searches in a single codemode script that filters the results and returns only what matters."
version: 0.18.1
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Tokens, MCP, Codemode, Efficiency]
    related_skills: [whoosh-memory:photos, whoosh-memory:veille, whoosh-memory:collections]
---

# Code mode: one script instead of twenty calls

Each tool call costs a round trip with the model, and its whole result enters the context. With the
**codemode** plugin (tool `codemode`), you write a short JavaScript script that calls tools in a
loop, filters and aggregates, and returns only the final answer.

## When to use it

- 3 or more tool calls for the same task (looping over files, pages, results).
- Large results of which you only need part (list of PRs, web pages, photo entries).
- MCP calls in series: `tools.mcp__<server>__<tool>(args)` is always available in the script.

For a single simple call, call the tool directly: a script adds nothing.

## whoosh-memory tools in a script

In codemode, the memory tools have a dedicated version (if the admin added them to `extra_tools`):

| Tool | Use |
|---|---|
| `tools.wm_skill_search({query, limit, category})` | search skills |
| `tools.wm_collection_search({query, collections, where, fields, limit})` | non-private collections, photos included |
| `tools.wm_veille_search({query, topics, since_days, limit, collections})` | saved research |
| `tools.wm_veille_add({url, title, summary, key_points, topics, published_at, lang, collection})` | save a source |

Conversations (`whoosh_search`) are not available there, for privacy reasons: call the
`whoosh_search` tool directly. `searchTools("words")` and `describeTool(name)` give the available
tools and their schema.

## Examples

Save several research sources in a single call:

```js
const sources = [ /* {url, title, summary, topics, published_at} prepared above */ ];
const done = [];
for (const s of sources) {
  const r = tools.wm_veille_add(s);
  done.push(r.error ? `${s.url}: ${r.error}` : s.url);
}
return done;
```

Photos: return only the paths and two fields:

```js
const r = tools.wm_collection_search({collections: ["holidays"], where: {level: "soft"},
                                      fields: ["outfit", "setting"], limit: 20});
return r.results.map(x => `${x.filename}: ${x.fields.outfit} (${x.fields.setting})`);
```

MCP in series, reduced result:

```js
const prs = tools.mcp__github__list_pull_requests({owner: "dorel14", repo: "whoosh-ng", state: "open"});
return prs.map(p => ({n: p.number, t: p.title, ci: p.mergeable_state}));
```

## Rules

- The script sees neither files nor network: everything goes through `tools.*`. Default timeout 30 s
  (`timeout` parameter, 120 s at most); for a long loop, split it into several scripts.
- Return the useful minimum (`return`), not raw objects.
- A tool error raises an exception: wrap it in `try/catch` inside a loop so as not to lose the work
  already done.
- Hermes' approvals also apply to calls made from the script.
