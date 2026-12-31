"""Zero-dependency unittest suite for skills/atlas-notes/scripts/atlas.py."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "skills" / "atlas-notes" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import atlas  # noqa: E402

HARBOR = ROOT / "examples" / "harbor-library" / "workspace"
EXPECTED_NOTE = ROOT / "examples" / "harbor-library" / "expected" / "hold-expiry.md"


def _run_cli(*args: str) -> tuple[int, dict]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            code = atlas.run(list(args))
        except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
            print(json.dumps({"error": str(exc)}))
            code = 2
    return code, json.loads(buf.getvalue())


class TestFrontmatterAndTitles(unittest.TestCase):
    def test_empty_key_does_not_bleed_across_newline(self) -> None:
        text = "---\nid:\ntype: concept\nsummary:\nstatus: draft\n---\n# Real Title\n"
        meta, body = atlas.parse_frontmatter(text)
        self.assertEqual(meta["id"], "")
        self.assertEqual(meta["type"], "concept")
        self.assertEqual(meta["summary"], "")
        self.assertEqual(meta["status"], "draft")
        title, _ = atlas.extract_title_and_headings(body, "fallback")
        self.assertEqual(title, "Real Title")

    def test_unclosed_and_inline_dashes_and_quotes(self) -> None:
        unclosed = "---\nid: ghost\n# Body Heading\nBody text\n"
        meta, body = atlas.parse_frontmatter(unclosed)
        self.assertEqual(meta, {})
        self.assertEqual(body, unclosed)

        inline = '---\nid: note-1 # inline comment\nsummary: "Before --- After"\ntitle: "He said \'hi\'"\n---\r\n# Ignored\r\n'
        meta2, _ = atlas.parse_frontmatter(inline)
        self.assertEqual(meta2["id"], "note-1")
        self.assertEqual(meta2["summary"], "Before --- After")
        self.assertEqual(meta2["title"], "He said 'hi'")

    def test_h1_ignores_yaml_and_fenced_code_comments(self) -> None:
        text = "---\n# yaml comment\nid: a\n---\n```bash\n# shell comment\necho hi\n```\n# Actual Heading   \n"
        _, body = atlas.parse_frontmatter(text)
        title, headings = atlas.extract_title_and_headings(body, "fallback")
        self.assertEqual(title, "Actual Heading")
        self.assertIn("actual-heading", headings)
        self.assertNotIn("shell-comment", headings)


class TestLinksSearchAndSecurity(unittest.TestCase):
    def test_harbor_library_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            shutil.copytree(HARBOR, ws)

            code, chk = _run_cli("check", str(ws), "--health")
            self.assertEqual(code, 0, chk)
            self.assertEqual(chk["notes"], 4)
            self.assertEqual(chk["errors"], [])

            code, idx = _run_cli("index", str(ws))
            self.assertEqual(code, 0, idx)
            self.assertEqual(idx["indexed"], 4)
            catalog = json.loads((ws / ".atlas" / "catalog.json").read_text(encoding="utf-8"))
            for row in catalog["notes"]:
                self.assertNotIn("text", row)

            code, res = _run_cli("search", str(ws), "48 hours pickup window", "--limit", "5")
            self.assertEqual(code, 0, res)
            self.assertFalse(res["index_stale"])
            self.assertEqual(res["index_state"], "current")
            paths = [r["path"] for r in res["results"]]
            self.assertIn("Sources/Desk Policy.md", paths)
            self.assertIn("Sources/Board Proposal 2026-02.md", paths)

            # Copy expected decision note into workspace -> check passes & index goes stale
            shutil.copyfile(EXPECTED_NOTE, ws / "Decisions" / "hold-expiry.md")
            code, chk2 = _run_cli("check", str(ws))
            self.assertEqual(code, 0, chk2)
            self.assertEqual(chk2["notes"], 5)

            code, res2 = _run_cli("search", str(ws), "hold expiry", "--limit", "5")
            self.assertEqual(code, 0, res2)
            self.assertTrue(res2["index_stale"])
            self.assertEqual(res2["results"][0]["path"], "Decisions/hold-expiry.md")

    def test_markdown_links_wikilinks_code_blocks_and_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "Sources").mkdir()
            (ws / "Notes").mkdir()
            (ws / "Sources" / "Spec.md").write_text("---\nid: spec\n---\n# Spec\n## Details\nValid.\n", encoding="utf-8")
            (ws / "Notes" / "A.md").write_text(
                "---\nid: dup\n---\n# A\n"
                "Good wiki: [[Spec | Alias]] and [[Sources/Spec\\|TableAlias]] and [[spec#Details]]\n"
                "Good md: [spec](../Sources/Spec.md#details)\n"
                "Code ignored: `[[MissingInline]]` and `[bad](missing.md)`\n"
                "```\n[[MissingFence]]\n```\n"
                "Bad dir: [[Notes]]\n"
                "Bad md: [broken](../Sources/Missing.md)\n",
                encoding="utf-8",
            )
            (ws / "Notes" / "B.md").write_text("---\nid: dup\n---\n# B\nValid.\n", encoding="utf-8")

            code, chk = _run_cli("check", str(ws))
            self.assertEqual(code, 1, chk)
            codes = {e["code"] for e in chk["errors"]}
            self.assertIn("duplicate_id", codes)
            self.assertIn("broken_link", codes)
            details = " ".join(e["detail"] for e in chk["errors"])
            self.assertIn("Notes/A.md", details)
            self.assertIn("Notes/B.md", details)
            self.assertIn("[[Notes]]", details)
            self.assertIn("Missing.md", details)
            self.assertNotIn("MissingInline", details)
            self.assertNotIn("MissingFence", details)
            self.assertNotIn("TableAlias", details)

    def test_word_token_search_avoids_substring_noise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "a.md").write_text("---\nid: note-a\n---\n# Validation guide\nAlways keep inputs valid.\n", encoding="utf-8")
            (ws / "b.md").write_text("---\nid: note-b\n---\n# ID policy\nAssign every note a stable id.\n", encoding="utf-8")
            code, res = _run_cli("search", str(ws), "id")
            self.assertEqual(code, 0)
            self.assertEqual([r["path"] for r in res["results"]], ["b.md"])

    def test_stamp_status_tracks_files_graph_evidence_and_graph_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".atlas").mkdir()
            (ws / ".atlas" / "profile.json").write_text(
                json.dumps({"knowledge_roots": ["Notes"], "graph_scope": ["Notes"]}),
                encoding="utf-8",
            )
            (ws / "Notes").mkdir()
            (ws / "Notes" / "a.md").write_text("# A\n", encoding="utf-8")
            (ws / "graphify-out").mkdir()
            (ws / "graphify-out" / "graph.json").write_text(json.dumps({"nodes": [{"id": "a"}]}), encoding="utf-8")
            (ws / "graphify-out" / "GRAPH_REPORT.md").write_text("# Report\n", encoding="utf-8")

            code, _ = _run_cli(
                "stamp", str(ws),
                "--files", "Notes/a.md",
                "--graph", "graphify-out/graph.json",
                "--evidence", "graphify-out/GRAPH_REPORT.md",
            )
            self.assertEqual(code, 0)

            code, st = _run_cli("status", str(ws))
            self.assertEqual(code, 0, st)
            self.assertEqual(st["state"], "current")

            # Add an untracked note inside graph_scope -> stale
            (ws / "Notes" / "b.md").write_text("# B\n", encoding="utf-8")
            code, st2 = _run_cli("status", str(ws))
            self.assertEqual(code, 1, st2)
            self.assertEqual(st2["untracked_files"], ["Notes/b.md"])

            # Delete evidence report -> evidence_changed = True
            (ws / "graphify-out" / "GRAPH_REPORT.md").unlink()
            code, st3 = _run_cli("status", str(ws))
            self.assertEqual(code, 1, st3)
            self.assertTrue(st3["evidence_changed"])

    def test_malformed_json_and_path_escape_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".atlas").mkdir()
            (ws / ".atlas" / "catalog.json").write_text("[]", encoding="utf-8-sig")
            (ws / "note.md").write_text("# Hello\n", encoding="utf-8")
            code, err = _run_cli("search", str(ws), "hello")
            self.assertEqual(code, 2)
            self.assertIn("error", err)

            (ws / ".atlas" / "profile.json").write_text(
                json.dumps({"knowledge_roots": ["../outside"]}),
                encoding="utf-8",
            )
            code2, err2 = _run_cli("check", str(ws))
            self.assertEqual(code2, 2)
            self.assertIn("escapes", err2["error"])


if __name__ == "__main__":
    unittest.main()
