---
name: photos
description: "Index a folder of photos described by a vision model with chosen fields (outfit, place, level…), follow batch descriptions and find images by criteria."
version: 0.22.0
author: David Orel (dorel14)
license: MIT
metadata:
  hermes:
    tags: [Memory, Photos, Vision, Index]
    related_skills: [whoosh-memory:collections, whoosh-memory:diagnostic, whoosh-memory:code-mode]
---

# Photo collections

A photo collection gives each image an **entry** whose fields are chosen by the user. The configured
vision model (Hermes, an MCP server such as moondream, or an OpenAI-compatible API) fills the entry;
it is then indexed and filterable. The model writes the values in the language set by
`photos_language` (by default, Hermes' language).

## Create

1. Check that the vision model answers: `whoosh_vision_test(path="/path/a_photo.jpg")`. On error,
   see the skill `whoosh-memory:diagnostic`.
2. Have the user say which information matters (or suggest some, then get it approved) and give an
   **example entry** in `photo_schema`:

   ```
   whoosh_collections(action="create", name="holidays",
     description="Holiday photos: places, people, activities",
     paths=["/opt/data/photos/holidays"],
     photo_schema={"setting": "cabin / outdoor / bed / etc.",
                   "outfit": "outfit description",
                   "level": "soft / suggestive / sensual / nsfw",
                   "keywords": ["winter", "selfie"],
                   "short_description": "one sentence"},
     prompt="Family photos taken outdoors.",
     limit=20)
   ```

   | Example value | Type | Search |
   |---|---|---|
   | `"a / b / c"` | list of choices | exact value |
   | `"a / b / etc."` or other text | free text (the text guides the model) | words in the field |
   | list `[...]` | keywords | all requested words |
   | number | number | value or range |

   - Prefer lists of choices for what is used to filter (level, season, framing): the model can only
     answer one of the values.
   - A collection has at most 30 fields; `filename` and `path` are added automatically.
   - Field names and choice values are kept as written: write them in the language the users will
     search with.
3. **Videos and GIFs**: add `media="videos"` (`.gif .mp4 .webm .mov .mkv .m4v`). They need the
   MCP vision backend and a tool that accepts a video, for example
   `vision_tool="analyze_animation_json"`. `vision_tool` also works for an image collection, to use
   another MCP tool than the default one. Videos larger than `photos_video_max_mb` (9 MB by default)
   are skipped.
4. **Instructions** (`prompt`): context and style. `prompt_mode="complete"` (default) puts them
   before the field instructions; `prompt_mode="replace"` sends them alone, for a small model
   (moondream) that answers in free text: the answer then goes into the field whose name contains
   "description". `{fields}` in the instructions is replaced by the list of fields.

## Describe in batches

- `whoosh_collections(action="index", name="holidays", limit=50)` describes at most `limit` images
  (default: `photos_batch_size` setting). In a normal session the batch runs in the background; in
  cron, it runs during the call.
- Follow the progress with `whoosh_collections(action="list")` (`last_scan`: `described`, `cached`,
  `pending`, `errors`) or on the Whoosh Memory page (Webapp, Hermes Desktop).
- Check the quality with `whoosh_collections(action="check", name="holidays")`: many "undetermined"
  or empty values mean the instructions or the model do not fit the schema. The page's "Preview"
  shows each photo with its values, the model's raw answer, and can test the instructions on one
  image without indexing.
- Run it again while `pending` > 0. For a large folder, suggest a cron job that calls
  `whoosh_collections(action="index", name="holidays", limit=100)` every hour.
- Descriptions are cached by content hash: a renamed or moved photo is not described again. Adding a
  field or changing the instructions (`action="update"`) redoes the descriptions; changing a field's
  type is refused (create a new field).
- `errors`: unreadable images or unreachable model; they are retried on the next run. `warnings`
  report a value outside the list or a free-text answer.

## Search

- By criteria: `whoosh_collection_search(collections=["holidays"], where={"level": "soft",
  "keywords": ["beach"]})`. List of choices: one value or a list (any of them); keywords: a word or a
  list (all of them); number: `{"min": 2, "max": 5}`.
- By text: `query="red dress sunset"`, can be combined with `where`.
- Without `query`, results are sorted from newest to oldest.
- The result gives `path`, `filename` and `fields`. To show an image, use its `path` with the
  platform's file sending tool.

To go through many results or chain several searches, use a codemode script (skill
`whoosh-memory:code-mode`, tool `wm_collection_search`) and only return the useful fields (`fields`).

## Rules

- Never invent a field value: answer with what the entry holds, or say it is empty.
- Respect the requested level: if the user or the conversation (group, possible minors) sets a
  limit, filter with `where` and do not offer images beyond it.
- Creating, changing or indexing a collection requires an admin or an allowed agent (cron,
  sub-agent); photo collections are never injected into the context automatically.

## Media users send you

Photos, GIFs and videos sent in a conversation are deleted from Hermes' cache after 24 hours.
Depending on the "Visual memory" setting (`media_memory`):

- `auto`: each received media is kept for you, described by the vision model, as a memory of that
  conversation. Nothing to do.
- `tool`: call `whoosh_media_keep(note="...")` when a media is worth keeping (the user asks you to
  remember it, or it will matter later). Without `path`, it keeps the media of the current message;
  add a note with who or what it is ("Léo's birthday, sent by Marie").
- `off`: `whoosh_media_keep` is not in your tools; do not promise to remember a picture.

Find them later with `whoosh_search(query="beach photo Marie")`: the result gives the description,
who sent it, where, and the file path (to show it again or analyse it with a vision tool). A media
received in a group is only found in that group; in private, only for that person. Deleting the
memory with `whoosh_forget` also deletes the kept copy. For a whole folder of photos, use a photo
collection instead (above).
