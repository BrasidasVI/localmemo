"""Automated verification for public repository documentation, curated results, and hygiene."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import unittest
from urllib.parse import unquote

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
VALID_GRADES = {"pass", "partial", "fail", "error", None}

# Anchored secret patterns that avoid false positives on words like "risk-" or "task-".
SECRET_PATTERNS = [
    ("openai_or_subq_key", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}")),
    (
        "subq_env_assignment",
        re.compile(r"SUBQ_API_KEY\s*=\s*['\"]?(?!<|your|\$|x\b|test\b|dummy\b)[A-Za-z0-9_-]{8,}"),
    ),
]
HOME_PATH_RE = re.compile(r"/home/[A-Za-z0-9._-]+/")
METRIC_TAG_RE = re.compile(r"<!--\s*metric:([a-z0-9_]+)(?::(n|answered))?\s*-->(\d+/\d+)<!--\s*/metric\s*-->")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
FENCE_RE = re.compile(r"```.*?```", re.DOTALL)


def _count_grades(questions: list[dict], keys: list[str]) -> dict[str, int]:
    counts = {"pass": 0, "partial": 0, "fail": 0, "error": 0, "n": 0, "answered": 0}
    for q in questions:
        for k in keys:
            val = q["grades"][k]
            if val is None:
                continue
            counts[val] += 1
            counts["n"] += 1
            if val in ("pass", "partial", "fail"):
                counts["answered"] += 1
    return counts


def _git_publish_files() -> list[pathlib.Path] | None:
    try:
        chk = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if chk.returncode != 0 or chk.stdout.strip() != "true":
            return None
        res = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError:
        return None
    return [REPO_ROOT / line for line in res.stdout.splitlines() if line.strip()]


class TestPublicDocs(unittest.TestCase):
    def test_summary_json_schema_and_totals(self) -> None:
        summary_path = REPO_ROOT / "results" / "summary.json"
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        questions = data["questions"]
        self.assertEqual(len(questions), 18)

        ids = [q["id"] for q in questions]
        self.assertEqual(len(ids), len(set(ids)), "Duplicate question IDs in summary.json")

        for q in questions:
            self.assertIn(q["set"], {"cross", "fresh"})
            self.assertIn(q["corpus"], {"caa2021", "corporations_act", "far"})
            self.assertIn(q["category"], {"override", "completeness", "general"})
            for k, val in q["grades"].items():
                self.assertIn(val, VALID_GRADES, f"Invalid grade {val!r} for {q['id']}.{k}")

        totals = data["totals"]
        expected = {
            "local_4b_savant": _count_grades(questions, ["local_4b_savant"]),
            "local_4b_sonnet": _count_grades(questions, ["local_4b_sonnet"]),
            "local_4b_savant_sonnet": _count_grades(questions, ["local_4b_savant", "local_4b_sonnet"]),
            "local_4b_neon": _count_grades(questions, ["local_4b_neon"]),
            "local_4b_all_3_readers": _count_grades(
                questions, ["local_4b_savant", "local_4b_sonnet", "local_4b_neon"]
            ),
            "local_9b_savant": _count_grades(questions, ["local_9b_savant"]),
            "local_9b_sonnet": _count_grades(questions, ["local_9b_sonnet"]),
            "local_9b_opus": _count_grades(questions, ["local_9b_opus"]),
            "local_9b_all_readers": _count_grades(
                questions, ["local_9b_savant", "local_9b_sonnet", "local_9b_opus"]
            ),
            "frontier_savant": _count_grades(questions, ["frontier_savant"]),
            "frontier_opus": _count_grades(questions, ["frontier_opus"]),
            "frontier_gemini": _count_grades(questions, ["frontier_gemini"]),
        }
        for key, exp in expected.items():
            self.assertEqual(totals[key], exp, f"Mismatch in totals[{key!r}]")

        rt = data["redaction_test"]
        self.assertEqual(
            totals["redaction_links_redacted"],
            {
                "pass": rt["redacted_links_found"],
                "partial": 0,
                "fail": rt["planted_override_links"] - rt["redacted_links_found"],
                "error": 0,
                "n": rt["planted_override_links"],
                "answered": rt["planted_override_links"],
            },
        )
        self.assertEqual(
            totals["redaction_links_plain"],
            {
                "pass": rt["plain_links_found"],
                "partial": 0,
                "fail": rt["planted_override_links"] - rt["plain_links_found"],
                "error": 0,
                "n": rt["planted_override_links"],
                "answered": rt["planted_override_links"],
            },
        )

    def test_headline_metrics_match_summary(self) -> None:
        totals = json.loads((REPO_ROOT / "results" / "summary.json").read_text(encoding="utf-8"))["totals"]
        for rel in ("README.md", "docs/RESEARCH.md"):
            path = REPO_ROOT / rel
            self.assertTrue(path.exists(), f"Missing {rel}")
            text = path.read_text(encoding="utf-8")
            matches = METRIC_TAG_RE.findall(text)
            self.assertGreater(len(matches), 0, f"No metric tags found in {rel}")
            for key, denom_field, observed in matches:
                self.assertIn(key, totals, f"Unknown metric key {key!r} in {rel}")
                denom_key = denom_field or "n"
                expected = f"{totals[key]['pass']}/{totals[key][denom_key]}"
                self.assertEqual(observed, expected, f"Metric drift for {key} in {rel}: {observed} != {expected}")

    def test_markdown_links_resolve(self) -> None:
        files = _git_publish_files()
        if files is None:
            md_files = [
                p
                for p in REPO_ROOT.rglob("*.md")
                if not any(part in {".venv", ".git", "node_modules", "runs", ".countersign"} for part in p.parts)
            ]
        else:
            md_files = [p for p in files if p.suffix == ".md" and p.exists()]

        broken: list[str] = []
        for md in md_files:
            rel = md.relative_to(REPO_ROOT).as_posix()
            if rel.startswith("docs/plans/"):
                continue
            body = FENCE_RE.sub("", md.read_text(encoding="utf-8", errors="replace"))
            for raw_target in MD_LINK_RE.findall(body):
                target = raw_target.strip().split()[0]
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target_path = unquote(target.split("#", 1)[0])
                if not target_path:
                    continue
                if target_path.startswith("runs/") or "/runs/" in target_path:
                    broken.append(f"{rel} -> {raw_target} (links into git-ignored runs/)")
                    continue
                resolved = (md.parent / target_path).resolve()
                if not resolved.exists():
                    broken.append(f"{rel} -> {raw_target} (not found)")
        self.assertEqual(broken, [], "Broken Markdown links:\n" + "\n".join(broken))

    def test_secret_patterns_unit(self) -> None:
        # Must catch synthetic keys
        self.assertIsNotNone(SECRET_PATTERNS[0][1].search("key = sk-proj-0123456789abcdefghijkl"))
        self.assertIsNotNone(SECRET_PATTERNS[1][1].search("SUBQ_API_KEY=real_secret_token_12345"))
        # Must NOT false-positive on ordinary words or placeholders
        for safe in ("high-risk-profile", "task-84", "SUBQ_API_KEY=<your-key>", "SUBQ_API_KEY=$SUBQ_API_KEY"):
            for name, pat in SECRET_PATTERNS:
                self.assertIsNone(pat.search(safe), f"Pattern {name} false-positived on {safe!r}")

    def test_repo_wide_secret_and_path_hygiene(self) -> None:
        files = _git_publish_files()
        if files is None:
            self.skipTest("Not inside a git work-tree; skipping git-enumerated repo hygiene scan")

        findings: list[str] = []
        for path in files:
            if not path.exists() or path.is_dir():
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel == ".env" or rel.startswith(".countersign/") or "/.countersign/" in rel:
                findings.append(f"Forbidden private path in publish set: {rel}")
                continue
            if rel.startswith("docs/plans/") or rel == "tests/test_public_docs.py":
                continue
            if path.stat().st_size > 5 * 1024 * 1024:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if HOME_PATH_RE.search(text):
                findings.append(f"Local /home/ path found in {rel}")
            for name, pat in SECRET_PATTERNS:
                if pat.search(text):
                    findings.append(f"Secret pattern {name} matched in {rel}")
        self.assertEqual(findings, [], "Hygiene findings:\n" + "\n".join(findings))

    def test_harness_and_eval_indexes_complete(self) -> None:
        harness_readme = (REPO_ROOT / "harness" / "README.md").read_text(encoding="utf-8")
        for py in sorted((REPO_ROOT / "harness").glob("*.py")):
            self.assertIn(py.name, harness_readme, f"{py.name} missing from harness/README.md")

        eval_readme = (REPO_ROOT / "eval" / "README.md").read_text(encoding="utf-8")
        ignored_eval = {"README.md", "chat answers.txt"}
        for item in sorted((REPO_ROOT / "eval").iterdir()):
            if item.is_file() and item.name not in ignored_eval:
                self.assertIn(item.name, eval_readme, f"{item.name} missing from eval/README.md")


if __name__ == "__main__":
    unittest.main()
