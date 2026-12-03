"""The scheduled schema check reports publisher changes without touching the pinned files."""
import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/check_schema_drift.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("check_schema_drift", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SchemaDriftTests(unittest.TestCase):
    def setUp(self):
        self.checker = load_checker()
        self.manifest = json.loads((ROOT / "assets/schemas/manifest.json").read_text(encoding="utf-8"))
        self.pinned = {
            entry["url"]: (ROOT / "assets/schemas" / entry["file"]).read_bytes()
            for entry in self.manifest["schemas"]
            if entry["status"] == "downloaded"
        }

    def test_pinned_files_match_their_recorded_hashes(self):
        # The check compares the publisher with the manifest, so the manifest must describe the files.
        for entry in self.manifest["schemas"]:
            if entry["status"] == "downloaded":
                with self.subTest(schema=entry["file"]):
                    self.assertEqual(hashlib.sha256(self.pinned[entry["url"]]).hexdigest(), entry["sha256"])

    def test_unchanged_publisher_reports_nothing(self):
        self.assertEqual(self.checker.compare(self.manifest, self.pinned.get), ([], []))

    def test_changed_removed_and_newly_published_schemas_are_drift(self):
        urls = sorted(self.pinned)
        unavailable = next(e["url"] for e in self.manifest["schemas"] if e["status"] != "downloaded")
        served = dict(self.pinned)
        served[urls[0]] += b"\n"
        del served[urls[1]]
        served[unavailable] = b"{}"
        drift, unchecked = self.checker.compare(self.manifest, served.get)
        self.assertEqual(unchecked, [])
        self.assertEqual(len(drift), 3)
        self.assertTrue(any(urls[0] in line and "differs" in line for line in drift))
        self.assertTrue(any(urls[1] in line and "no longer published" in line for line in drift))
        self.assertTrue(any(unavailable in line and "now published" in line for line in drift))

    def test_a_failed_read_or_foreign_host_is_unchecked_not_drift(self):
        def offline(url):
            raise OSError("network unreachable")

        drift, unchecked = self.checker.compare(self.manifest, offline)
        self.assertEqual(drift, [])
        self.assertEqual(len(unchecked), len(self.manifest["schemas"]))
        foreign = {"schemas": [{"url": "https://example.invalid/schema.json", "status": "downloaded"}]}
        self.assertEqual(self.checker.compare(foreign, self.pinned.get)[1],
                         ["https://example.invalid/schema.json: not on the approved schema host"])


if __name__ == "__main__":
    unittest.main()
