<div align="center">

# Atlas-Notes

**Give your AI assistant a real project memory — stored in plain Markdown files you own forever.**

<p>
  <a href="https://github.com/Noraara/Atlas-Notes/actions/workflows/ci.yml"><img src="https://github.com/Noraara/Atlas-Notes/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/Storage-Plain%20Markdown%20%7C%20Obsidian-0f766e?style=flat-square" alt="Plain Markdown and Obsidian">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2563eb?style=flat-square" alt="MIT License"></a>
</p>

<p>
  <a href="#how-memory-survives-a-new-chat">How It Works</a> ·
  <a href="#what-a-verified-decision-looks-like">Live Example</a> ·
  <a href="#why-local-markdown-wins">Why Local Markdown</a> ·
  <a href="#quick-start">Quick Start</a>
</p>

</div>

---

Open a fresh AI chat on a real project and you immediately burn ten minutes re-explaining past decisions, pasting policy docs, and correcting summaries that accidentally mixed an unapproved draft idea into an active rule.

**Atlas-Notes** turns any local Markdown folder or Obsidian vault into a verifiable project memory for Codex, Claude Code, and Antigravity — **with zero cloud lock-in, zero vector databases, and zero Python dependencies.**

## How memory survives a new chat

```mermaid
flowchart LR
    A["Session 1<br/>Reads original policy<br/>(Sources/Desk Policy.md)"] --> B["Saves decision note<br/>(Decisions/hold-expiry.md)<br/>approved vs. proposed"]
    B --> C["Local integrity check<br/>atlas.py check & index"]
    C --> D["Session 2 (Fresh Chat)<br/>Recovers decision + verifies<br/>exact source section"]
    B -. "Policy edited later?" .-> E["SHA-256 staleness &<br/>broken links flagged"]
    E -.-> D
```

---

## What a verified decision looks like

In the bundled [`Harbor Library`](examples/harbor-library/README.md) workspace, the approved desk policy sets hold pickups to **48 hours**, while a newer February board document **proposes** extending weekends to 72 hours. Instead of blending both documents into a blurry summary, Atlas-Notes keeps status and evidence crystal clear:

```markdown
---
id: harbor-library-hold-expiry
summary: Holds expire 48 hours after pickup notification; a 72-hour weekend extension remains proposed only
type: decision
scope: harbor-library
status: approved
updated: 2026-02-10
---
# Hold expiry

Reserved items expire **48 hours after the pickup notification** so uncollected books return to circulation promptly.

## Evidence
- [Desk Policy](../Sources/Desk%20Policy.md#pickup-window) (approved `2026-01-15`).
```

Next session, a fresh assistant searches the workspace locally, sees both the `approved` policy and the `proposed` extension side-by-side, and answers with exact citations instead of guessing.

---

## Why local Markdown wins

- **Works where your notes already live.** Point it at an Obsidian vault or any plain folder of `.md` files — human-readable forever, diffable in Git, zero proprietary database.
- **Catches wiki rot before your agent hallucinates.** `atlas.py check --health` validates duplicate IDs, `[[wikilinks]]`, and `[Markdown](links)` (ignoring code blocks), plus orphan notes and aging checks (`--max-age-days`).
- **Knows when caches go stale.** Stamps exact SHA-256 hashes across source notes, `.atlas/catalog.json` (slim metadata only — no duplicated note text), and optional [Graphify](https://github.com/Graphify-Labs/graphify) graphs.
- **Fail-closed safety by default.** Rejects `../` path escapes and symlinks, writes indexes atomically (`mkstemp` + `fsync` + `os.replace`), and never executes commands declared in a repo's `native_validator`.

---

## Quick start

### Try it on `Harbor Library` right now (Python 3.9+, zero install)

```sh
python skills/atlas-notes/scripts/atlas.py check examples/harbor-library/workspace --health --format text
python skills/atlas-notes/scripts/atlas.py search examples/harbor-library/workspace "48 hours pickup window" --limit 5
python -m unittest discover -s tests -v
```

### Install the skill

```sh
# Codex
gh skill install Noraara/Atlas-Notes atlas-notes --agent codex --scope user

# Claude Code
gh skill install Noraara/Atlas-Notes atlas-notes --agent claude-code --scope user
```

<details>
<summary><b>Inspect sample search JSON, all 5 CLI subcommands, and manual agent install paths</b></summary>

<br>

#### Exact JSON returned by `atlas.py search`

```json
{
  "index_state": "missing",
  "index_stale": true,
  "results": [
    {
      "path": "Sources/Board Proposal 2026-02.md",
      "kind": "source",
      "id": "harbor-library-proposal-2026-02",
      "title": "Board Proposal 2026-02",
      "summary": "Proposed extension of the hold pickup window from 48 to 72 hours (not yet approved)",
      "status": "proposed",
      "score": 32,
      "matched_terms": ["48", "hours", "pickup", "window"],
      "snippet": "## Proposed pickup extension",
      "line": 4
    },
    {
      "path": "Sources/Desk Policy.md",
      "kind": "source",
      "id": "harbor-library-policy",
      "title": "Desk Policy",
      "summary": "Approved desk rules for hold pickup windows and book renewals",
      "status": "approved",
      "score": 23,
      "matched_terms": ["48", "hours", "pickup", "window"],
      "snippet": "## Pickup window",
      "line": 4
    }
  ]
}
```

#### CLI commands (`skills/atlas-notes/scripts/atlas.py`)

| Command | What it does |
| :--- | :--- |
| `atlas.py check WORKSPACE --health` | Validates duplicate IDs, `[[wikilinks]]`, and `[Markdown](links)` (ignoring code blocks); `--health` checks missing frontmatter, orphans, and `--max-age-days` |
| `atlas.py index WORKSPACE` | Runs `check` and atomically writes slim metadata + SHA-256 hashes to `.atlas/catalog.json` |
| `atlas.py search WORKSPACE "query" --limit 5` | Token-aware ranked search across `knowledge_roots` and `source_roots` with snippets and `index_state` |
| `atlas.py stamp WORKSPACE --files ... --graph ... --evidence ...` | Records SHA-256 fingerprints for an optional Graphify build |
| `atlas.py status WORKSPACE` | Reports `current`, `stale`, or `missing` across stamped files, `graph.json`, `GRAPH_REPORT.md`, and `graph_scope` |

Add `--format text` to `check`, `index`, `search`, or `status` for compact terminal output.

#### Manual agent install folders

Copy [`skills/atlas-notes`](skills/atlas-notes) into:

| Agent | Single project | All projects |
| :--- | :--- | :--- |
| **Codex** | `.agents/skills/` | `~/.agents/skills/` |
| **Claude Code** | `.claude/skills/` | `~/.claude/skills/` |
| **Antigravity** | `.agents/skills/` | `~/.gemini/config/skills/` |

#### References & templates

[Workspace adoption](skills/atlas-notes/references/workspace.md) · [Scoped retrieval](skills/atlas-notes/references/retrieval.md) · [Ingest & maintenance](skills/atlas-notes/references/maintenance.md) · [Graphify integration](skills/atlas-notes/references/graphify.md) · [Note template](skills/atlas-notes/assets/note.md) · [Profile template](skills/atlas-notes/assets/profile.json) · [Handoff packet](skills/atlas-notes/assets/packet.md)

</details>

---

## Standalone first — connects across your workflow

Atlas-Notes works completely on its own in any folder or Obsidian vault. When you run larger multi-step projects, it hands verified decisions cleanly to [Workflow-Coordinator](https://github.com/Noraara/Workflow-Coordinator) (`atlas-workflow/v1` packets) and pairs with [Tokenwise](https://github.com/Noraara/Tokenwise) for lean active-session code reads.

## License

Released under the [MIT license](LICENSE).

## Credit

Made by [Noraara](https://github.com/Noraara).
