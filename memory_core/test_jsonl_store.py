"""JSONL canonical store: same guarantees as the JSON store, one record per line."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core import CorruptStoreError, Proposal, TransactionalMemoryStore

REPO_ROOT = Path(__file__).resolve().parent.parent


def _fact(i: str, **kw) -> dict:
    return {"id": i, "type": "fact", "status": "active", "scope": "S", "claim": f"claim {i}", **kw}


def _prop(i: str, pid: str, role: str = "owner") -> Proposal:
    return Proposal(writer_id="w", role=role, action="add", record=_fact(i), proposal_id=pid)


class JsonlStoreTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = Path(self.td.name) / "memory.jsonl"

    def tearDown(self):
        self.td.cleanup()

    def test_a_json_object_in_a_jsonl_file_is_rejected_not_read_as_json(self):
        """Proves the JSONL reader is the one in use: the legacy object layout must not be accepted."""
        self.path.write_text(json.dumps({"schema_version": 1, "applied_proposal_ids": [], "records": [_fact("F-1")]}, indent=2) + "\n",
                             encoding="utf-8")
        with self.assertRaises(CorruptStoreError):
            TransactionalMemoryStore(self.path).load()

    def test_a_jsonl_layout_in_a_json_file_is_rejected_not_read_as_jsonl(self):
        legacy = Path(self.td.name) / "memory.json"
        legacy.write_text(json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": []}}) + "\n" +
                          json.dumps(_fact("F-1")) + "\n", encoding="utf-8")
        with self.assertRaises(CorruptStoreError):
            TransactionalMemoryStore(legacy).load()

    def test_roundtrip_one_record_per_line_with_header(self):
        store = TransactionalMemoryStore(self.path)
        store.apply_proposals([_prop("F-1", "p1"), _prop("F-2", "p2")], trusted_role="owner")
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)
        header = json.loads(lines[0])["_header"]
        self.assertEqual(header["schema_version"], 1)
        self.assertEqual(header["applied_proposal_ids"], ["p1", "p2"])
        self.assertEqual([json.loads(l)["id"] for l in lines[1:]], ["F-1", "F-2"])
        records, applied = TransactionalMemoryStore(self.path).load()
        self.assertEqual([r["id"] for r in records], ["F-1", "F-2"])
        self.assertEqual(applied, {"p1", "p2"})

    def test_replayed_proposal_is_idempotent(self):
        store = TransactionalMemoryStore(self.path)
        store.apply_proposals([_prop("F-1", "p1")], trusted_role="owner")
        before = self.path.read_bytes()
        store.apply_proposals([_prop("F-1", "p1")], trusted_role="owner")
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_store_is_a_new_store(self):
        self.assertEqual(TransactionalMemoryStore(self.path).load(), ([], set()))

    def test_existing_empty_or_damaged_file_fails_closed_and_is_not_overwritten(self):
        header = json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": []}})
        bad = {
            "empty": "",
            "whitespace": "  \n",
            "no header": json.dumps(_fact("F-1")) + "\n",
            "truncated line": header + "\n" + '{"id": "F-1", "ty',
            "record not an object": header + "\n[1, 2]\n",
            "duplicate id": header + "\n" + json.dumps(_fact("F-1")) + "\n" + json.dumps(_fact("F-1")) + "\n",
            "record without id": header + "\n" + json.dumps({"type": "fact"}) + "\n",
            "second header": header + "\n" + header + "\n",
            "blank line in the middle": header + "\n\n" + json.dumps(_fact("F-1")) + "\n",
        }
        for label, content in bad.items():
            self.path.write_text(content, encoding="utf-8")
            store = TransactionalMemoryStore(self.path)
            with self.assertRaises(CorruptStoreError, msg=label):
                store.load()
            with self.assertRaises(CorruptStoreError, msg=label):
                store.apply_proposals([_prop("F-9", "p9")], trusted_role="owner")
            self.assertEqual(self.path.read_text(encoding="utf-8"), content, label)

    def test_crash_before_replace_leaves_the_previous_snapshot(self):
        store = TransactionalMemoryStore(self.path)
        store.apply_proposals([_prop("F-1", "p1")], trusted_role="owner")
        before = self.path.read_bytes()

        def boom(_tmp):
            raise RuntimeError("crash")

        with self.assertRaises(RuntimeError):
            store.apply_proposals([_prop("F-2", "p2")], trusted_role="owner", crash_hook=boom)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(TransactionalMemoryStore(self.path).recover_orphan_temps(), 1)

    def test_unicode_survives_and_ids_are_not_reordered(self):
        rec = _fact("F-9")
        rec["claim"] = "Не змінюй підрахунок"
        TransactionalMemoryStore(self.path).apply_proposals(
            [Proposal(writer_id="w", role="owner", action="add", record=rec, proposal_id="p"), _prop("F-1", "p2")],
            trusted_role="owner")
        records, _ = TransactionalMemoryStore(self.path).load()
        self.assertEqual([r["id"] for r in records], ["F-9", "F-1"])
        self.assertEqual(records[0]["claim"], "Не змінюй підрахунок")

    def test_derived_cache_in_jsonl_stays_read_only(self):
        src = Path(self.td.name) / "FACTS.yaml"
        src.write_text("schema_version: 1\nfacts: []\n", encoding="utf-8")
        from memory_core import compute_file_sha256
        store = TransactionalMemoryStore(self.path)
        store.write_derived_cache([_fact("F-1")], {"FACTS.yaml": compute_file_sha256(src)}, source_root=Path(self.td.name))
        with self.assertRaises(PermissionError):
            store.apply_proposals([_prop("F-2", "p2")], trusted_role="owner")
        src.write_text("schema_version: 1\nfacts: [changed]\n", encoding="utf-8")
        from memory_core import StaleDerivedCacheError
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.path).load()

    def test_json_extension_keeps_the_old_format(self):
        legacy = Path(self.td.name) / "memory.json"
        TransactionalMemoryStore(legacy).apply_proposals([_prop("F-1", "p1")], trusted_role="owner")
        self.assertEqual(json.loads(legacy.read_text(encoding="utf-8"))["records"][0]["id"], "F-1")

    def test_four_processes_writing_concurrently_lose_nothing(self):
        script = (
            "import sys; from pathlib import Path; from memory_core import Proposal, TransactionalMemoryStore\n"
            "i=sys.argv[2]\n"
            "TransactionalMemoryStore(Path(sys.argv[1])).apply_proposals([Proposal(writer_id='w'+i, role='owner', action='add',"
            " record={'id':'F-'+i,'type':'fact','status':'active','scope':'S','claim':'c'+i}, proposal_id='p'+i)], trusted_role='owner')\n")
        procs = [subprocess.Popen([sys.executable, "-B", "-c", script, str(self.path), str(n)], cwd=REPO_ROOT,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in range(4)]
        for p in procs:
            _, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err.decode())
        records, applied = TransactionalMemoryStore(self.path).load()
        self.assertEqual(sorted(r["id"] for r in records), ["F-0", "F-1", "F-2", "F-3"])
        self.assertEqual(applied, {"p0", "p1", "p2", "p3"})

    def test_cli_query_reads_a_jsonl_store(self):
        TransactionalMemoryStore(self.path).apply_proposals([_prop("F-1", "p1")], trusted_role="owner")
        res = subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", "query", "--store", str(self.path),
                              "--task", "claim", "--symbol", "S"], cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "ok")
        got = subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", "get", "--store", str(self.path), "--id", "F-1"],
                             cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual(json.loads(got.stdout)["record"]["id"], "F-1")


if __name__ == "__main__":
    unittest.main()
