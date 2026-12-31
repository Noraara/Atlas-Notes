# Harbor Library example

This worked example demonstrates source-backed project memory, competing-proposal visibility, exclusion boundaries, and automated integrity checks across two AI sessions.

## Workspace layout

- `workspace/.atlas/profile.json` — maps `knowledge_roots` (`Projects`, `Decisions`), `source_roots` (`Sources`), and `exclude` (`Drafts`).
- `workspace/Projects/Project Handoff.md` — active project overview linking decisions and policies.
- `workspace/Decisions/renewal-limit.md` — existing approved decision note.
- `workspace/Sources/Desk Policy.md` — approved policy (`48-hour` pickup window, `2` renewals).
- `workspace/Sources/Board Proposal 2026-02.md` — competing `proposed` 72-hour extension (must stay visible as *proposed*, never overwriting active policy).
- `workspace/Drafts/scratch-ideas.md` — excluded draft containing an intentional broken `[[Nonexistent Future Note]]` link to prove `exclude` enforcement.

## Verify locally with `atlas.py` (Python 3.9+, zero dependencies)

```sh
python skills/atlas-notes/scripts/atlas.py check examples/harbor-library/workspace --health
python skills/atlas-notes/scripts/atlas.py search examples/harbor-library/workspace "48 hours pickup window" --limit 5
```

`check` validates all 4 in-scope notes (both Markdown and wikilinks) while skipping `Drafts/scratch-ideas.md`. `search` surfaces both `Sources/Desk Policy.md` (approved 48-hour rule) and `Sources/Board Proposal 2026-02.md` (unapproved 72-hour proposal) with line snippets.

## Try the two-session AI workflow

Copy [`workspace`](workspace) (including `.atlas/profile.json`) to a disposable folder and run:

1. **Session 1 (read-only lookup):**
   > Use $atlas-notes to find the hold expiry rule and whether any proposal conflicts with it. Cite the original sources. Read only.
2. **Session 1 (authorized write):**
   > Use $atlas-notes to save our hold expiry decision under Decisions/hold-expiry.md, citing both the approved Desk Policy section and the unapproved Board Proposal.
   Compare the saved note with [expected/hold-expiry.md](expected/hold-expiry.md) (which passes `atlas.py check` verbatim when placed under `workspace/Decisions/`).
3. **Session 2 (fresh chat):**
   > Use $atlas-notes to tell me when reservations expire and why. Cite the decision note and the original policy section. Read only.
   To hand those verified rules to an implementation workflow, see [expected/context-packet.md](expected/context-packet.md).
