"""Deterministic codebase X-ray (scripts/codebase.py): docs/CODEBASE.md stays byte-identical to the tracked tree and AST imports."""
from __future__ import annotations

import copy
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import codebase  # noqa: E402
import features  # noqa: E402

CAT = features.load()
FILES = features.tracked()


class CodebaseXRay(unittest.TestCase):
    def test_codebase_doc_matches_generator(self):
        self.assertEqual(codebase.stale(CAT, files=FILES), [])
        text = codebase.DOC.read_text(encoding="utf-8")
        m = re.search(r"codebase-source-sha256: ([0-9a-f]{64})", text)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), codebase.seal(codebase.inspect_repo(CAT, files=FILES)))

    def test_every_runtime_python_module_is_listed(self):
        text = codebase.DOC.read_text(encoding="utf-8")
        for p in FILES:
            if (p.startswith("poc/") or p.startswith("scripts/")) and p.endswith(".py") and not Path(p).name.startswith("test_"):
                self.assertIn(f"| `{p}` |", text, p)

    def test_same_tree_same_bytes(self):
        self.assertEqual(codebase.markdown(CAT, files=FILES), codebase.markdown(copy.deepcopy(CAT), files=list(FILES)))

    def test_changed_data_is_detected(self):
        rows = codebase.inspect_repo(CAT, files=FILES)
        other = copy.deepcopy(rows)
        other[0]["summary"] = "tampered summary"
        self.assertNotEqual(codebase.seal(rows), codebase.seal(other))

    def test_readme_and_contributing_link_codebase(self):
        for doc in ("README.md", "CONTRIBUTING.md"):
            self.assertRegex((ROOT / doc).read_text(encoding="utf-8"), r"\]\((docs/)?CODEBASE\.md\)", doc)


if __name__ == "__main__":
    unittest.main()
