# Optional Graphify integration

Use the installed upstream [Graphify skill and CLI](https://github.com/Graphify-Labs/graphify). Graphify’s code extraction and its semantic processing of notes or media have different coverage and costs. Check the installed version and supported input formats.

## Use an existing graph

1. Locate the graph for the selected workspace and check freshness first: run `python skills/atlas-notes/scripts/atlas.py status "WORKSPACE"`. It verifies the recorded source files, `graph.json`, build evidence (`GRAPH_REPORT.md`), and any untracked notes under `graph_scope`.
2. Run a focused query. Use `--budget 1500` for broader multi-note knowledge questions (`graphify query "How is hold expiry applied?" --graph PATH_TO_GRAPH_JSON --budget 1500`), or narrow to `--depth 2 --budget 800` when tracing a single symbol or dependency (matching [Tokenwise](https://github.com/Noraara/Tokenwise) narrow-lookup defaults).
3. Verify decisive claims in the original files. Preserve the distinction between explicit connections, inferred connections, and ambiguous matches. A missing, partial, or stale graph calls for direct retrieval unless the user authorizes a refresh.

## Build or refresh when authorized

Give Graphify the intended workspace, allowed paths from `graph_scope` or the task, exclusions, and output location. Keep generated artifacts separate from maintained notes. Code-only extraction cannot establish coverage of Markdown or media.

When coverage is verified, record SHA-256 hashes with the Atlas helper:

```sh
python skills/atlas-notes/scripts/atlas.py stamp "WORKSPACE" --files "Sources/Desk Policy.md" "Decisions/renewal-limit.md" --graph "graphify-out/graph.json" --evidence "graphify-out/GRAPH_REPORT.md"
python skills/atlas-notes/scripts/atlas.py status "WORKSPACE"
```

If a refresh fails, retain any useful last graph as `stale` and reopen the original source files when needed.
