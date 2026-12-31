# Workspace adoption

Choose one project or knowledge folder for the task. Find its current project handoff, source register, and maintenance guidance before opening unrelated folders.

For an existing Markdown collection or Obsidian vault, preserve its folders, IDs, metadata, links, and validator. If repeated use benefits from a stable mapping, copy the [profile template](../assets/profile.json) to `.atlas/profile.json` and edit the paths relative to the workspace root. Built-in skip directories (`.git`, `.obsidian`, `.atlas`, `graphify-out`, `node_modules`, `__pycache__`, `.venv`) are always excluded; entries in `exclude` are additive. `native_validator` is advisory documentation only — `atlas.py` **never executes commands from profiles**.

For a new workspace, start with what the project needs. Use `Projects` for active outcomes, `Areas` for ongoing responsibilities, `Resources` for reusable reference material, and `Archive` for inactive material. `Inbox` and `Sources` can hold material to review and original evidence. Use [the project handoff template](../assets/project-profile.md) if one is missing and [the note template](../assets/note.md) when there is no local convention.

## Optional Python helper (`atlas.py`)

Run these commands with Python 3.9+ (zero dependencies). Exit codes: `0` = ok, `1` = validation/staleness signal, `2` = runtime/usage error. Pass `--format text` for concise human-readable summaries instead of JSON.

```sh
python skills/atlas-notes/scripts/atlas.py check "WORKSPACE" --health
python skills/atlas-notes/scripts/atlas.py index "WORKSPACE"
python skills/atlas-notes/scripts/atlas.py search "WORKSPACE" "48 hours pickup window" --limit 5
```

- `check` validates duplicate IDs, Obsidian `[[wikilinks]]`, and relative Markdown links `[label](path)` while ignoring links inside code blocks. Add `--health` (and optional `--max-age-days N`) to report orphan notes, missing frontmatter, and stale dates as warnings without failing exit `0` unless `--strict` is set.
- `index` runs `check` and atomically writes a slim metadata catalog (no full note bodies) to `.atlas/catalog.json`.
- `search` scans both `knowledge_roots` and `source_roots` (filter with `--scope all|knowledge|source`), scores word tokens with multi-term coverage, returns line snippets, and reports `index_state` (`current`, `stale`, or `missing`) without mutating files.

Creating a workspace, building an index, and editing notes are separate operations. Resolve missing workspace paths with the user before creating anything.
