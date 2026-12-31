"""Bounded local Markdown index, link integrity checks, and explicit graph freshness.

Standard library only (Python 3.9+). Never executes commands read from workspace profiles.
Exit codes: 0 = ok, 1 = validation or staleness signal, 2 = runtime or usage error.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from urllib.parse import unquote

SKIP_DIRS = frozenset({
    ".git",
    ".obsidian",
    ".atlas",
    "graphify-out",
    "node_modules",
    "__pycache__",
    ".venv",
})
IGNORED_FILES = frozenset({"AGENTS.md", "CLAUDE.md"})
FENCE_RE = re.compile(r"(?m)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
WIKILINK_RE = re.compile(r"!?\[\[([^\]]+)\]\]")
MDLINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
TOKEN_RE = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class NoteRecord:
    path: str
    kind: str  # "knowledge" | "source"
    title: str
    note_id: str
    summary: str
    note_type: str
    scope: str
    status: str
    updated: str
    aliases: tuple[str, ...]
    sha256: str
    body: str
    headings: frozenset[str]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_json(path: Path, obj: Any) -> None:
    """Write JSON atomically via temp file + fsync + os.replace in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".atlas-write-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(obj, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def inside(root: Path, value: str) -> Path:
    """Resolve a workspace-relative path and fail closed if it escapes root."""
    candidate = Path(value)
    if candidate.anchor:
        raise ValueError(f"Path must be workspace-relative: {value}")
    resolved = (root / candidate).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Path escapes workspace: {value}")
    return resolved


def local_artifact(root: Path, filename: str) -> Path:
    atlas_dir = root / ".atlas"
    if atlas_dir.is_symlink() or (atlas_dir.exists() and atlas_dir.resolve() != atlas_dir):
        raise ValueError("Atlas directory must not be a symlink or junction")
    path = atlas_dir / filename
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"Atlas artifact must use its workspace path: {filename}")
    return path


def _profile_paths(root: Path, profile: dict[str, Any], key: str, default: list[str]) -> list[Path]:
    values = profile.get(key, default)
    if not isinstance(values, list) or any(not isinstance(p, str) or not p.strip() for p in values):
        raise ValueError(f"Profile '{key}' must be a list of non-empty workspace-relative paths")
    return [inside(root, p) for p in values]


def load_profile(root: Path) -> tuple[dict[str, Any], list[Path], list[Path], list[Path], list[Path]]:
    """Load optional .atlas/profile.json without executing any validator commands."""
    profile_path = local_artifact(root, "profile.json")
    if not profile_path.exists():
        return {}, [root], [], [], []
    raw = json.loads(profile_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("Workspace profile must be a JSON object")
    knowledge_roots = _profile_paths(root, raw, "knowledge_roots", ["."])
    source_roots = _profile_paths(root, raw, "source_roots", [])
    excluded = _profile_paths(root, raw, "exclude", [])
    graph_scope = _profile_paths(root, raw, "graph_scope", [])
    return raw, knowledge_roots, source_roots, excluded, graph_scope


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _strip_inline_comment(value: str) -> str:
    in_quote: str | None = None
    for idx, ch in enumerate(value):
        if ch in ("'", '"'):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
        elif ch == "#" and in_quote is None and (idx == 0 or value[idx - 1].isspace()):
            return value[:idx].rstrip()
    return value.rstrip()


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse optional YAML frontmatter bounded by own-line `---` markers; return (meta, body)."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n").rstrip(" \t") != "---":
        return {}, text

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].rstrip("\r\n").rstrip(" \t") == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text

    meta: dict[str, Any] = {}
    front_lines = [line.rstrip("\r\n") for line in lines[1:end_idx]]
    idx = 0
    while idx < len(front_lines):
        line = front_lines[idx]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            idx += 1
            continue
        match = re.match(r"^([A-Za-z0-9_-]+)[ \t]*:[ \t]*(.*)$", line)
        if not match:
            idx += 1
            continue
        key = match.group(1).strip()
        raw_val = _strip_inline_comment(match.group(2))
        if raw_val.startswith("[") and raw_val.endswith("]"):
            inner = raw_val[1:-1].strip()
            items = [_strip_quotes(part) for part in inner.split(",") if _strip_quotes(part)] if inner else []
            meta[key] = items
            idx += 1
        elif raw_val == "":
            # Support indented YAML sequence items under an empty scalar header; never bleed into next key.
            items: list[str] = []
            nxt = idx + 1
            while nxt < len(front_lines):
                sub = front_lines[nxt]
                item_m = re.match(r"^[ \t]+-[ \t]+(.+)$", sub)
                if item_m:
                    items.append(_strip_quotes(_strip_inline_comment(item_m.group(1))))
                    nxt += 1
                elif not sub.strip():
                    nxt += 1
                else:
                    break
            meta[key] = items if items else ""
            idx = nxt
        else:
            meta[key] = _strip_quotes(raw_val)
            idx += 1

    body = "".join(lines[end_idx + 1 :])
    return meta, body


def strip_code(body: str) -> str:
    without_fences = FENCE_RE.sub("", body)
    return INLINE_CODE_RE.sub("", without_fences)


def slugify_heading(text: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", text.strip().casefold())
    return re.sub(r"[-\s]+", "-", slug).strip("-")


def extract_title_and_headings(body: str, fallback: str) -> tuple[str, frozenset[str]]:
    clean = strip_code(body)
    title = ""
    slugs: set[str] = set()
    for match in HEADING_RE.finditer(clean):
        level = len(match.group(1))
        text = match.group(2).strip()
        if text:
            slugs.add(slugify_heading(text))
            if level == 1 and not title:
                title = text
    return title or fallback, frozenset(slugs)


def _walk_markdown(root: Path, included: list[Path], excluded: list[Path]) -> list[Path]:
    if not included:
        return []

    def permitted(path: Path) -> bool:
        return not any(path.is_relative_to(skip) for skip in excluded)

    found: list[Path] = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        base = Path(directory)
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in SKIP_DIRS
            and not name.startswith(".")
            and not (base / name).is_symlink()
            and (base / name).resolve() == base / name
            and permitted(base / name)
            and any((base / name).is_relative_to(t) or t.is_relative_to(base / name) for t in included)
        )
        for name in sorted(files):
            path = base / name
            if path.suffix.lower() != ".md" or name in IGNORED_FILES:
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            if permitted(path) and any(path.is_relative_to(t) for t in included):
                found.append(path)
    return found


def scan_workspace(root: Path) -> tuple[list[NoteRecord], list[Path]]:
    """Scan knowledge_roots and source_roots; return (records, excluded_paths)."""
    _, knowledge_roots, source_roots, excluded, _ = load_profile(root)
    seen: dict[str, str] = {}
    ordered_paths: list[tuple[Path, str]] = []

    for path in _walk_markdown(root, knowledge_roots, excluded):
        rel = path.relative_to(root).as_posix()
        seen[rel] = "knowledge"
        ordered_paths.append((path, "knowledge"))

    for path in _walk_markdown(root, source_roots, excluded):
        rel = path.relative_to(root).as_posix()
        if rel not in seen:
            seen[rel] = "source"
            ordered_paths.append((path, "source"))

    records: list[NoteRecord] = []
    for path, kind in ordered_paths:
        text = path.read_text(encoding="utf-8-sig")
        meta, body = parse_frontmatter(text)
        fallback_title, headings = extract_title_and_headings(body, path.stem)
        title = str(meta.get("title") or "").strip() or fallback_title
        raw_aliases = meta.get("aliases", [])
        if isinstance(raw_aliases, str):
            aliases = tuple(a.strip() for a in raw_aliases.split(",") if a.strip())
        elif isinstance(raw_aliases, list):
            aliases = tuple(str(a).strip() for a in raw_aliases if str(a).strip())
        else:
            aliases = ()
        records.append(
            NoteRecord(
                path=path.relative_to(root).as_posix(),
                kind=kind,
                title=title,
                note_id=str(meta.get("id") or "").strip(),
                summary=str(meta.get("summary") or "").strip(),
                note_type=str(meta.get("type") or "").strip(),
                scope=str(meta.get("scope") or "").strip(),
                status=str(meta.get("status") or "").strip(),
                updated=str(meta.get("updated") or "").strip(),
                aliases=aliases,
                sha256=digest(path),
                body=body,
                headings=headings,
            )
        )
    records.sort(key=lambda r: r.path)
    return records, excluded


def _is_excluded(path: Path, excluded: list[Path]) -> bool:
    return any(path.is_relative_to(skip) for skip in excluded)


def _resolve_disk_file(root: Path, note_path: str, target: str, excluded: list[Path]) -> Path | None:
    norm_target = target.replace("\\", "/").lstrip("/")
    if not norm_target:
        return None
    note_dir = Path(note_path).parent
    candidates = [norm_target, (note_dir / norm_target).as_posix()]
    if not norm_target.casefold().endswith(".md"):
        candidates.extend([norm_target + ".md", (note_dir / (norm_target + ".md")).as_posix()])

    for cand in candidates:
        try:
            resolved = inside(root, cand)
        except ValueError:
            continue
        if resolved.is_file() and not resolved.is_symlink() and not _is_excluded(resolved, excluded):
            return resolved
    return None


def validate_workspace(
    root: Path,
    records: list[NoteRecord],
    excluded: list[Path],
    *,
    include_health: bool = False,
    max_age_days: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate duplicate IDs, wikilinks, and relative Markdown links. Returns (errors, warnings)."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    id_owners: dict[str, list[str]] = {}
    name_index: dict[str, set[str]] = {}
    path_lookup: dict[str, NoteRecord] = {}
    inbound_counts: dict[str, int] = {r.path: 0 for r in records}

    for rec in records:
        path_lookup[rec.path.casefold()] = rec
        if rec.note_id:
            id_owners.setdefault(rec.note_id, []).append(rec.path)
        for key in (rec.title, Path(rec.path).stem, *rec.aliases):
            if key:
                name_index.setdefault(key.casefold(), set()).add(rec.path)

    for note_id, owners in sorted(id_owners.items()):
        if len(owners) > 1:
            errors.append({
                "code": "duplicate_id",
                "path": owners[0],
                "detail": f"Duplicate id '{note_id}' across {', '.join(owners)}",
                "candidates": owners,
            })

    for rec in records:
        clean_body = strip_code(rec.body)

        # 1. Obsidian [[wikilinks]]
        for raw_target in WIKILINK_RE.findall(clean_body):
            # Support escaped pipes inside Markdown tables: [[Note\|Alias]]
            no_alias = re.split(r"(?:\\\|)|(?:\|)", raw_target, maxsplit=1)[0].strip()
            target_part, _, anchor_part = no_alias.partition("#")
            target = target_part.strip()
            anchor = slugify_heading(anchor_part) if anchor_part.strip() else ""
            if not target:
                if anchor and anchor not in rec.headings:
                    warnings.append({
                        "code": "missing_anchor",
                        "path": rec.path,
                        "detail": f"Heading anchor '#{anchor_part.strip()}' not found in {rec.path}",
                    })
                continue

            norm_t = target.replace("\\", "/").lstrip("/")
            if norm_t.startswith("./"):
                norm_t = norm_t[2:]
            key = norm_t.casefold()

            if key in name_index:
                matches = sorted(name_index[key])
                if len(matches) > 1:
                    errors.append({
                        "code": "ambiguous_link",
                        "path": rec.path,
                        "detail": f"Ambiguous wikilink '[[{target}]]' matches {', '.join(matches)}",
                        "candidates": matches,
                    })
                    continue
                target_rec = path_lookup[matches[0].casefold()]
                inbound_counts[target_rec.path] = inbound_counts.get(target_rec.path, 0) + 1
                if anchor and anchor not in target_rec.headings:
                    warnings.append({
                        "code": "missing_anchor",
                        "path": rec.path,
                        "detail": f"Heading '#{anchor_part.strip()}' not found in {target_rec.path}",
                    })
                continue

            with_md = norm_t if norm_t.casefold().endswith(".md") else f"{norm_t}.md"
            if with_md.casefold() in path_lookup:
                target_rec = path_lookup[with_md.casefold()]
                inbound_counts[target_rec.path] = inbound_counts.get(target_rec.path, 0) + 1
                if anchor and anchor not in target_rec.headings:
                    warnings.append({
                        "code": "missing_anchor",
                        "path": rec.path,
                        "detail": f"Heading '#{anchor_part.strip()}' not found in {target_rec.path}",
                    })
                continue

            disk_file = _resolve_disk_file(root, rec.path, norm_t, excluded)
            if disk_file is not None:
                rel_disk = disk_file.relative_to(root).as_posix()
                if rel_disk in inbound_counts:
                    inbound_counts[rel_disk] += 1
                if anchor and rel_disk.casefold() in path_lookup and anchor not in path_lookup[rel_disk.casefold()].headings:
                    warnings.append({
                        "code": "missing_anchor",
                        "path": rec.path,
                        "detail": f"Heading '#{anchor_part.strip()}' not found in {rel_disk}",
                    })
                continue

            errors.append({
                "code": "broken_link",
                "path": rec.path,
                "detail": f"Unresolved wikilink '[[{raw_target}]]'",
            })

        # 2. Standard relative Markdown links [label](target)
        for raw_href in MDLINK_RE.findall(clean_body):
            href = raw_href.strip().split()[0].strip("<>")
            if not href or href.startswith(("http://", "https://", "mailto:", "tel:")):
                continue
            path_part, _, anchor_part = href.partition("#")
            decoded_path = unquote(path_part.strip())
            anchor = slugify_heading(unquote(anchor_part)) if anchor_part.strip() else ""
            if not decoded_path:
                if anchor and anchor not in rec.headings:
                    warnings.append({
                        "code": "missing_anchor",
                        "path": rec.path,
                        "detail": f"Heading anchor '#{anchor_part.strip()}' not found in {rec.path}",
                    })
                continue

            disk_file = _resolve_disk_file(root, rec.path, decoded_path, excluded)
            if disk_file is None:
                errors.append({
                    "code": "broken_link",
                    "path": rec.path,
                    "detail": f"Unresolved Markdown link '({raw_href})'",
                })
                continue
            rel_disk = disk_file.relative_to(root).as_posix()
            if rel_disk in inbound_counts:
                inbound_counts[rel_disk] += 1
            if anchor and rel_disk.casefold() in path_lookup and anchor not in path_lookup[rel_disk.casefold()].headings:
                warnings.append({
                    "code": "missing_anchor",
                    "path": rec.path,
                    "detail": f"Heading '#{anchor_part.strip()}' not found in {rel_disk}",
                })

    if include_health:
        today = dt.date.today()
        for rec in records:
            if not rec.note_id:
                warnings.append({
                    "code": "missing_frontmatter",
                    "path": rec.path,
                    "detail": "Note is missing a frontmatter 'id'",
                })
            if rec.kind == "knowledge" and not rec.path.startswith("Projects/") and inbound_counts.get(rec.path, 0) == 0:
                warnings.append({
                    "code": "orphan_note",
                    "path": rec.path,
                    "detail": "Knowledge note has zero inbound links",
                })
            if max_age_days is not None and rec.updated:
                try:
                    updated_date = dt.date.fromisoformat(rec.updated)
                except ValueError:
                    warnings.append({
                        "code": "invalid_date",
                        "path": rec.path,
                        "detail": f"Frontmatter updated date '{rec.updated}' is not ISO YYYY-MM-DD",
                    })
                else:
                    age = (today - updated_date).days
                    if age > max_age_days:
                        warnings.append({
                            "code": "stale_note",
                            "path": rec.path,
                            "detail": f"Note updated {age} days ago (threshold: {max_age_days} days)",
                        })

    return errors, warnings


def _catalog_entry(rec: NoteRecord) -> dict[str, Any]:
    return {
        "path": rec.path,
        "kind": rec.kind,
        "id": rec.note_id,
        "title": rec.title,
        "summary": rec.summary,
        "status": rec.status,
        "updated": rec.updated,
        "sha256": rec.sha256,
    }


def _extract_snippet(body: str, terms: set[str]) -> tuple[int | None, str]:
    for idx, line in enumerate(body.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        line_tokens = set(TOKEN_RE.findall(stripped.casefold()))
        if line_tokens & terms:
            return idx, stripped[:160]
    return None, ""


def search_records(
    records: list[NoteRecord],
    query: str,
    *,
    scope: str = "all",
    limit: int = 5,
) -> list[dict[str, Any]]:
    terms = set(TOKEN_RE.findall(query.casefold()))
    if not terms:
        raise ValueError("Search query must include at least one searchable word")

    ranked: list[tuple[int, int, str, dict[str, Any]]] = []
    for rec in records:
        if scope != "all" and rec.kind != scope:
            continue
        title_tokens = set(TOKEN_RE.findall(rec.title.casefold()))
        id_tokens = set(TOKEN_RE.findall(f"{rec.note_id} {rec.path}".casefold()))
        summary_tokens = set(TOKEN_RE.findall(rec.summary.casefold()))
        body_tokens = set(TOKEN_RE.findall(rec.body.casefold()))
        alias_tokens = set(TOKEN_RE.findall(" ".join(rec.aliases).casefold()))

        score = 0
        matched: list[str] = []
        for term in sorted(terms):
            hit = False
            if term in title_tokens:
                score += 6
                hit = True
            if term in id_tokens or term in alias_tokens:
                score += 4
                hit = True
            if term in summary_tokens:
                score += 3
                hit = True
            if term in body_tokens:
                score += 1
                hit = True
            if hit:
                matched.append(term)
        if not matched:
            continue
        # Multi-term coverage bonus prevents single-word title hits from burying full-query matches.
        coverage_bonus = len(matched) * 4
        total_score = score + coverage_bonus
        line_no, snippet = _extract_snippet(rec.body, set(matched))
        ranked.append((
            total_score,
            len(matched),
            rec.path,
            {
                "path": rec.path,
                "kind": rec.kind,
                "id": rec.note_id,
                "title": rec.title,
                "summary": rec.summary,
                "status": rec.status,
                "score": total_score,
                "matched_terms": matched,
                "snippet": snippet,
                "line": line_no,
            },
        ))

    ranked.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [item[3] for item in ranked[:limit]]


def _positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if value < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="atlas.py",
        description="Bounded local Markdown index, integrity checker, and graph freshness tracker.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Validate duplicate IDs, wikilinks, and Markdown links.")
    p_check.add_argument("root", help="Workspace root directory.")
    p_check.add_argument("--health", action="store_true", help="Include orphan, missing-frontmatter, and stale warnings.")
    p_check.add_argument("--max-age-days", type=_positive_int, default=None, help="Warn on notes older than N days (with --health).")
    p_check.add_argument("--strict", action="store_true", help="Exit 1 when warnings are present.")
    p_check.add_argument("--format", choices=("json", "text"), default="json")

    p_index = sub.add_parser("index", help="Validate notes and write a slim metadata catalog to .atlas/catalog.json.")
    p_index.add_argument("root", help="Workspace root directory.")
    p_index.add_argument("--format", choices=("json", "text"), default="json")

    p_search = sub.add_parser("search", help="Rank matching notes and report catalog freshness.")
    p_search.add_argument("root", help="Workspace root directory.")
    p_search.add_argument("query", help="Search query string.")
    p_search.add_argument("--limit", type=_positive_int, default=5, help="Maximum results to return (>= 1).")
    p_search.add_argument("--scope", choices=("all", "knowledge", "source"), default="all")
    p_search.add_argument("--format", choices=("json", "text"), default="json")

    p_stamp = sub.add_parser("stamp", help="Record SHA-256 hashes for an explicit Graphify scope.")
    p_stamp.add_argument("root", help="Workspace root directory.")
    p_stamp.add_argument("--files", nargs="+", required=True, help="Workspace-relative files covered by the graph.")
    p_stamp.add_argument("--graph", required=True, help="Workspace-relative path to graph.json.")
    p_stamp.add_argument("--evidence", required=True, help="Workspace-relative path to GRAPH_REPORT.md or build log.")

    p_status = sub.add_parser("status", help="Check whether the recorded graph scope, graph, or evidence changed.")
    p_status.add_argument("root", help="Workspace root directory.")
    p_status.add_argument("--format", choices=("json", "text"), default="json")
    return parser


def _emit(payload: dict[str, Any], fmt: str, title: str = "") -> None:
    if fmt == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if title:
        print(title)
    for k, v in payload.items():
        if isinstance(v, list):
            print(f"{k}: {len(v)}")
            for item in v:
                if isinstance(item, dict):
                    summary = item.get("detail") or f"{item.get('path')} (score={item.get('score')}) - {item.get('title')}"
                    print(f"  - {summary}")
                else:
                    print(f"  - {item}")
        else:
            print(f"{k}: {v}")


def run(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace does not exist: {args.root}")

    if args.command == "check":
        records, excluded = scan_workspace(root)
        errs, warns = validate_workspace(
            root,
            records,
            excluded,
            include_health=args.health,
            max_age_days=args.max_age_days,
        )
        payload: dict[str, Any] = {"notes": len(records), "errors": errs}
        if warns or args.health:
            payload["warnings"] = warns
        _emit(payload, args.format, title="Atlas check")
        return 1 if (errs or (args.strict and warns)) else 0

    if args.command == "index":
        records, excluded = scan_workspace(root)
        errs, warns = validate_workspace(root, records, excluded)
        if errs:
            _emit({"errors": errs}, args.format, title="Atlas index failed")
            return 1
        atomic_json(
            local_artifact(root, "catalog.json"),
            {"schema": "atlas-index/v1", "notes": [_catalog_entry(r) for r in records]},
        )
        payload = {"indexed": len(records)}
        if warns:
            payload["warnings"] = warns
        _emit(payload, args.format, title="Atlas index")
        return 0

    if args.command == "search":
        records, _ = scan_workspace(root)
        index_path = local_artifact(root, "catalog.json")
        if not index_path.exists():
            index_state = "missing"
            index_stale = True
        else:
            raw_cat = json.loads(index_path.read_text(encoding="utf-8-sig"))
            if not isinstance(raw_cat, dict) or not isinstance(raw_cat.get("notes"), list):
                raise ValueError("Malformed .atlas/catalog.json: expected object with 'notes' list")
            old_map: dict[str, str] = {}
            for item in raw_cat["notes"]:
                if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("sha256"), str):
                    raise ValueError("Malformed entry in .atlas/catalog.json")
                old_map[item["path"]] = item["sha256"]
            cur_map = {r.path: r.sha256 for r in records}
            index_stale = old_map != cur_map
            index_state = "stale" if index_stale else "current"

        results = search_records(records, args.query, scope=args.scope, limit=args.limit)
        payload = {"index_state": index_state, "index_stale": index_stale, "results": results}
        _emit(payload, args.format, title=f"Atlas search: {args.query}")
        return 0

    manifest_path = local_artifact(root, "graph-scope.json")
    if args.command == "stamp":
        graph = inside(root, args.graph)
        evidence = inside(root, args.evidence)
        if not graph.is_file() or graph.is_symlink():
            raise ValueError(f"Graph file missing or invalid: {args.graph}")
        parsed = json.loads(graph.read_text(encoding="utf-8-sig"))
        if not isinstance(parsed, dict) or not isinstance(parsed.get("nodes"), list):
            raise ValueError("Invalid graph JSON: expected object with 'nodes' list")
        if not evidence.is_file() or evidence.is_symlink():
            raise ValueError(f"Build evidence file missing or invalid: {args.evidence}")

        fingerprints: dict[str, str] = {}
        for rel in args.files:
            target = inside(root, rel)
            if not target.is_file() or target.is_symlink():
                raise ValueError(f"Stamped source file missing or invalid: {rel}")
            fingerprints[target.relative_to(root).as_posix()] = digest(target)

        atomic_json(
            manifest_path,
            {
                "schema": "atlas-graph-scope/v1",
                "files": fingerprints,
                "graph": graph.relative_to(root).as_posix(),
                "graph_sha256": digest(graph),
                "evidence": evidence.relative_to(root).as_posix(),
                "evidence_sha256": digest(evidence),
            },
        )
        print(json.dumps({"stamped_files": len(fingerprints), "scope": "explicit-files-only"}))
        return 0

    # status
    if not manifest_path.exists():
        _emit({"state": "missing", "coverage": "unknown"}, args.format, title="Atlas graph status")
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(manifest, dict)
        or not isinstance(manifest.get("files"), dict)
        or not isinstance(manifest.get("graph"), str)
        or not isinstance(manifest.get("graph_sha256"), str)
    ):
        raise ValueError("Malformed .atlas/graph-scope.json")

    changed: list[str] = []
    for rel, expected_hash in sorted(manifest["files"].items()):
        if not isinstance(rel, str) or not isinstance(expected_hash, str):
            raise ValueError("Malformed file fingerprint in .atlas/graph-scope.json")
        path = inside(root, rel)
        if not path.is_file() or path.is_symlink() or digest(path) != expected_hash:
            changed.append(rel)

    graph = inside(root, manifest["graph"])
    graph_changed = not graph.is_file() or graph.is_symlink() or digest(graph) != manifest["graph_sha256"]

    evidence_rel = manifest.get("evidence")
    evidence_hash = manifest.get("evidence_sha256")
    evidence_changed = False
    if isinstance(evidence_rel, str) and evidence_rel:
        ev_path = inside(root, evidence_rel)
        if not ev_path.is_file() or ev_path.is_symlink():
            evidence_changed = True
        elif isinstance(evidence_hash, str) and digest(ev_path) != evidence_hash:
            evidence_changed = True

    _, _, _, excluded, graph_scope = load_profile(root)
    untracked: list[str] = []
    if graph_scope:
        scoped_now = {p.relative_to(root).as_posix() for p in _walk_markdown(root, graph_scope, excluded)}
        untracked = sorted(scoped_now - set(manifest["files"].keys()))

    is_stale = bool(changed or graph_changed or evidence_changed or untracked)
    payload = {
        "state": "stale" if is_stale else "current",
        "changed": changed,
        "graph_changed": graph_changed,
        "evidence_changed": evidence_changed,
        "untracked_files": untracked,
        "coverage": "profile-graph-scope" if graph_scope else "explicit-files-only",
        "indexed_files": len(manifest["files"]),
    }
    _emit(payload, args.format, title="Atlas graph status")
    return 1 if is_stale else 0


def main() -> int:
    try:
        return run()
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
