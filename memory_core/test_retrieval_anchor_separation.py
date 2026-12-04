"""Retrieval anchors (`retrieval_paths`) are separate from evidence provenance (`sources`).

Black-box fixtures: frozen DAEDAL records R-032/R-033/R-034 and the trial task text.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from memory_core import Proposal, TransactionalMemoryStore, WorktreeState
from memory_core.engine import MemoryIndex, record_retrieval_paths

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "evaluation/fixtures/retrieval_anchor"
TASK = (FIX / "task.txt").read_text().strip()
PATH = "aider/coders/editblock_coder.py"
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)

    def build(self, name="repo", retrieval_paths=None, target="R-034"):
        d = self.tmp / name
        (d / "memory").mkdir(parents=True)
        shutil.copy(FIX / "memory/facts.jsonl", d / "memory/facts.jsonl")
        out = []
        for line in (FIX / "memory/episodes.jsonl").read_text().splitlines():
            rec = json.loads(line)
            if retrieval_paths is not None and rec["id"] == target:
                rec["retrieval_paths"] = retrieval_paths
            out.append(json.dumps(rec))
        (d / "memory/episodes.jsonl").write_text("\n".join(out) + "\n")
        r = subprocess.run([sys.executable, "-B", str(ROOT / "memory/load_store.py"), "--repo", str(d)],
                           capture_output=True, text=True, env=ENV)
        self.assertEqual(r.returncode, 0, r.stderr)
        return d

    def query(self, d, *extra, schema=2):
        r = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "query", "--store", str(d / "memory/store.jsonl"),
             "--repo", str(d), "--response-schema", str(schema), "--task", TASK, *extra],
            capture_output=True, text=True, env=ENV)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @staticmethod
    def ids(res):
        adv = {a.get("id") or a.get("record_id") for a in res["applicable_advice"]}
        wh = {w["record_id"] for w in res["withheld"]}
        pv = {p["record_id"] for p in res.get("candidate_previews", [])}
        return adv, wh, pv


class RetrievalAnchorFixtures(_Base):
    # --- backward compatibility ---
    def test_unanchored_query_surfaces_r034(self):
        _, wh, _ = self.ids(self.query(self.build()))
        self.assertIn("R-034", wh)

    def test_legacy_record_with_path_anchor_still_dropped_by_anchor_dominance(self):
        adv, wh, _ = self.ids(self.query(self.build(), "--path", PATH, "--confirm-trigger", "R-034"))
        self.assertNotIn("R-034", adv | wh)
        self.assertIn("R-033", wh)

    def test_identical_anchor_confirmation_admits(self):
        adv, _, _ = self.ids(self.query(self.build(), "--confirm-trigger", "R-034"))
        self.assertEqual(adv, {"R-034"})

    def test_anchor_dominance_flag_still_honored(self):
        adv, _, _ = self.ids(self.query(self.build(), "--path", PATH, "--confirm-trigger", "R-034",
                                        "--no-anchor-dominance"))
        self.assertIn("R-034", adv)

    def test_unrelated_anchorless_record_still_dropped_with_declared_anchor(self):
        adv, wh, _ = self.ids(self.query(self.build(retrieval_paths=[PATH]), "--path", PATH))
        self.assertNotIn("R-032", adv | wh)

    # --- the fix ---
    def test_declared_retrieval_path_survives_path_anchor(self):
        _, wh, _ = self.ids(self.query(self.build(retrieval_paths=[PATH]), "--path", PATH))
        self.assertIn("R-034", wh)

    def test_declared_retrieval_path_confirmation_admits_with_path_anchor(self):
        adv, _, _ = self.ids(self.query(self.build(retrieval_paths=[PATH]), "--path", PATH,
                                        "--confirm-trigger", "R-034"))
        self.assertIn("R-034", adv)

    def test_declared_retrieval_path_survives_schema3_preview(self):
        _, _, pv = self.ids(self.query(self.build(retrieval_paths=[PATH]), "--path", PATH, schema=3))
        self.assertIn("R-034", pv)

    def test_non_matching_anchor_does_not_surface_declared_record(self):
        adv, _, _ = self.ids(self.query(self.build(retrieval_paths=[PATH]), "--path", "aider/commands.py"))
        self.assertNotIn("R-034", adv)

    def test_exact_path_match_only_no_directory_expansion(self):
        _, wh, _ = self.ids(self.query(self.build(retrieval_paths=[PATH]), "--path", "aider/coders"))
        self.assertIn("R-034", wh)

    def test_retrieval_paths_do_not_enter_source_freshness(self):
        a = self.build("a")
        b = self.build("b", retrieval_paths=[PATH])
        pick = lambda r: [(w["record_id"], w["reason"], w["verification_status"])
                          for w in r["withheld"] if w["record_id"] == "R-034"]
        ra = self.query(a, "--changed", PATH, "--confirm-trigger", "R-034")
        rb = self.query(b, "--changed", PATH, "--confirm-trigger", "R-034")
        self.assertEqual(pick(ra), pick(rb))

    def test_invalid_retrieval_paths_are_ignored_not_trusted(self):
        bad = self.build(retrieval_paths=["/etc/passwd", "../x.py", "", 7])
        self.query(bad, "--path", "/etc/passwd")
        adv, _, _ = self.ids(self.query(bad, "--path", PATH, "--confirm-trigger", "R-034"))
        self.assertNotIn("R-034", adv)

    # --- additional focused coverage ---
    def test_schema2_and_schema3_agree_on_candidate_set(self):
        d = self.build(retrieval_paths=[PATH])
        a2, w2, _ = self.ids(self.query(d, "--path", PATH, schema=2))
        a3, w3, p3 = self.ids(self.query(d, "--path", PATH, schema=3))
        self.assertEqual((a2, w2), (a3, w3))
        self.assertIn("R-034", p3 | w3)


class RetrievalPathsUnit(unittest.TestCase):
    def rec(self, rid="R-1", **kw):
        r = {"id": rid, "type": "episode", "status": "historical_observation", "trigger": "t",
             "scope": "s", "action": "a", "observation": "o", "verification_and_limits": "v",
             "sources": [{"path": "src/a.py", "line": 1}]}
        r.update(kw)
        return r

    def test_malformed_containers_ignored(self):
        for bad in ("src/b.py", {"src/b.py": 1}, 5, None, True, ("src/b.py",)):
            self.assertEqual(record_retrieval_paths(self.rec(retrieval_paths=bad)), [], bad)
        self.assertEqual(record_retrieval_paths(self.rec()), [])

    def test_invalid_entries_dropped_valid_kept(self):
        raw = ["ok/a.py", 7, None, "", "/abs.py", "../x.py", "a/../b.py", "C:/x.py", "C:\\x.py", "c:x.py",
               "a\\b.py", "./a.py", "a//b.py", "bad\0path", ["x"], {"p": 1}]
        self.assertEqual(record_retrieval_paths(self.rec(retrieval_paths=raw)), ["ok/a.py"])

    def test_duplicates_collapse_and_union_with_sources(self):
        idx = MemoryIndex([self.rec(retrieval_paths=["src/a.py", "src/b.py", "src/b.py"])])
        self.assertEqual(idx.paths_by_id["R-1"], frozenset({"src/a.py", "src/b.py"}))
        self.assertEqual(idx.by_path["src/b.py"], {"R-1"})

    def test_retrieval_only_path_never_enters_by_source_path(self):
        idx = MemoryIndex([self.rec(retrieval_paths=["src/b.py"])])
        self.assertIn("src/b.py", idx.by_path)
        self.assertNotIn("src/b.py", idx.by_source_path)
        self.assertEqual(idx.by_source_path["src/a.py"], {"R-1"})

    def test_retrieval_only_changes_do_not_invalidate_dependents(self):
        records = [self.rec(retrieval_paths=["anchor.py"]), self.rec("R-2", depends_on=["R-1"])]
        index = MemoryIndex(records)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "src").mkdir()
            (root / "src/a.py").touch()
            (root / "anchor.py").touch()
            state = WorktreeState.from_worktree(root, records, changed_paths={"anchor.py"})
            self.assertEqual(set(state.file_hashes), {"src/a.py"})
            self.assertEqual(index.propagate_source_changes(state), {})
            (root / "anchor.py").unlink()
            state = WorktreeState.from_worktree(root, records)
            self.assertEqual(state.missing_paths, set())
            self.assertEqual(index.propagate_source_changes(state), {})

    def test_record_without_field_unchanged(self):
        idx = MemoryIndex([self.rec()])
        self.assertEqual(idx.paths_by_id["R-1"], frozenset({"src/a.py"}))

    def test_writer_and_loader_round_trip_preserve_field(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "memory.jsonl"
            store = TransactionalMemoryStore(path)
            rec = self.rec(retrieval_paths=["src/b.py", 7, "../x"])
            store.apply_proposals([Proposal(writer_id="w", role="owner", action="add", record=rec,
                                            proposal_id="p1")])
            loaded = {r["id"]: r for r in TransactionalMemoryStore(path).load()[0]}
            self.assertEqual(loaded["R-1"]["retrieval_paths"], ["src/b.py", 7, "../x"])
            on_disk = [json.loads(l) for l in path.read_text().splitlines() if '"R-1"' in l]
            self.assertEqual(on_disk[0]["retrieval_paths"], ["src/b.py", 7, "../x"])
            self.assertEqual(record_retrieval_paths(loaded["R-1"]), ["src/b.py"])


if __name__ == "__main__":
    unittest.main()
