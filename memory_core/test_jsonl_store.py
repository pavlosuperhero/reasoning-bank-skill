"""JSONL canonical store: same guarantees as the JSON store, one record per line."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core import CorruptStoreError, Proposal, StaleDerivedCacheError, TransactionalMemoryStore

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

    def test_p1a_explicit_derived_mode_enforced_before_first_build(self):
        cache_path = Path(self.td.name) / "derived.jsonl"
        store = TransactionalMemoryStore(cache_path, storage_mode="derived")
        with self.assertRaises(StaleDerivedCacheError):
            store.load()
        with self.assertRaises(StaleDerivedCacheError):
            store.verify_derived_cache()
        with self.assertRaises(PermissionError):
            store.apply_proposals([_prop("F-1", "p1")], trusted_role="owner")
        self.assertFalse(cache_path.exists())

        prop = json.dumps({"writer_id": "w", "role": "owner", "action": "add", "proposal_id": "p1", "record": _fact("F-1")})
        res = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "propose", "--store", str(cache_path),
             "--storage-mode", "derived", "--proposal-json", prop],
            cwd=REPO_ROOT, env={**os.environ, "MEMORY_CORE_TRUSTED_ROLE": "owner"}, capture_output=True, text=True,
        )
        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "permission_denied")
        self.assertFalse(cache_path.exists())

        vc = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "verify-cache", "--store", str(cache_path)],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        self.assertEqual(vc.returncode, 2, vc.stdout + vc.stderr)
        self.assertEqual(json.loads(vc.stdout)["status"], "stale_derived_cache")

    def test_p1a_standalone_verify_cache_fails_closed(self):
        TransactionalMemoryStore(self.path, storage_mode="standalone").apply_proposals(
            [_prop("F-1", "p1")], trusted_role="owner"
        )
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.path).verify_derived_cache()

    def test_p1a_invalid_header_fields_fail_closed(self):
        rec_line = json.dumps(_fact("F-1")) + "\n"
        bad_headers = {
            "extra top-level key": json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": []}, "extra": 1}),
            "bad schema_version": json.dumps({"_header": {"schema_version": 99, "applied_proposal_ids": []}}),
            "bool schema_version": json.dumps({"_header": {"schema_version": True, "applied_proposal_ids": []}}),
            "bad applied_proposal_ids": json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": "not-a-list"}}),
            "empty derived_from": json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": [], "derived_from": {}}}),
            "non-dict derived_from": json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": [], "derived_from": []}}),
            "bad storage_mode": json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": [], "storage_mode": "bogus"}}),
            "missing integrity metadata": json.dumps({"_header": {"schema_version": 1, "applied_proposal_ids": []}}),
        }
        for label, header_line in bad_headers.items():
            content = header_line + "\n" + rec_line
            self.path.write_text(content, encoding="utf-8")
            with self.assertRaises(CorruptStoreError, msg=label):
                TransactionalMemoryStore(self.path).load()
            self.assertEqual(self.path.read_text(encoding="utf-8"), content, label)

    def test_p1b_deleting_complete_record_line_or_replacing_record_fails_closed(self):
        store = TransactionalMemoryStore(self.path)
        store.apply_proposals([_prop("F-1", "p1"), _prop("F-2", "p2")], trusted_role="owner")
        orig_lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(orig_lines), 3)

        # Whole-line deletion (valid JSONL, 1 record missing)
        truncated = "\n".join(orig_lines[:-1]) + "\n"
        self.path.write_text(truncated, encoding="utf-8")
        with self.assertRaises(CorruptStoreError):
            store.load()
        with self.assertRaises(CorruptStoreError):
            store.apply_proposals([_prop("F-3", "p3")], trusted_role="owner")
        self.assertEqual(self.path.read_text(encoding="utf-8"), truncated)

        # Record replacement with unchanged record count and same ID
        tampered_rec = _fact("F-2")
        tampered_rec["claim"] = "silently replaced claim"
        replaced = "\n".join([orig_lines[0], orig_lines[1], json.dumps(tampered_rec)]) + "\n"
        self.path.write_text(replaced, encoding="utf-8")
        with self.assertRaises(CorruptStoreError):
            store.load()

    def test_p1b_incomplete_snapshot_cannot_bypass_store_wide_governance(self):
        f_a = _fact("F-A", symbols=["retry_mode"], conflict_key="shared.retry_mode", conflict_value="a",
                    sources=[{"path": "a.py"}])
        f_b = _fact("F-B", symbols=["retry_mode"], conflict_key="shared.retry_mode", conflict_value="b",
                    sources=[{"path": "b.py"}])
        store = TransactionalMemoryStore(self.path)
        store.apply_proposals([
            Proposal(writer_id="w", role="owner", action="add", record=f_a, proposal_id="pa"),
            Proposal(writer_id="w", role="owner", action="add", record=f_b, proposal_id="pb"),
        ], trusted_role="owner")

        # Intact store: store-wide conflict withholds both
        res = store.build_index().query("retry_mode", paths=["a.py"], symbols=["retry_mode"])
        self.assertEqual(res.selected, [])
        self.assertTrue(any("store_wide_conflict_key:shared.retry_mode" in w.reason for w in res.withheld))

        # Delete F-B's complete line: without snapshot integrity check, F-A would be selected!
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.path.write_text("\n".join([lines[0], lines[1]]) + "\n", encoding="utf-8")
        with self.assertRaises(CorruptStoreError):
            store.build_index()
        cli_res = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "query", "--store", str(self.path),
             "--task", "retry_mode", "--path", "a.py", "--symbol", "retry_mode"],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        self.assertEqual(cli_res.returncode, 4, cli_res.stdout + cli_res.stderr)
        self.assertEqual(json.loads(cli_res.stdout)["status"], "corrupt_store")


if __name__ == "__main__":
    unittest.main()
