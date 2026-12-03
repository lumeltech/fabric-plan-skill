"""A destination may skip the public-schema check only for the exact saved export it names."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from runtime.codec import definition_hash, pack, save
from test_runtime import built


def schema_gap():
    """A definition that passes the structural checks but fails the public-schema check."""
    raw = built()["raw"]
    raw["planProperties.json"]["$schema"] = "https://example.invalid/unbundled-schema.json"
    return pack(raw)


class ReviewedSavedExportTests(unittest.TestCase):
    def run_api(self, action, reviewed, payload):
        """Run `plan.py api` until it stops; transport is replaced so nothing is sent."""
        config = {"apiBase": "https://api.fabric.microsoft.com/v1", "tokenEnvironment": "TEST_TOKEN",
                  "workspaceId": "w", "planId": "p", "name": "Plan", "authorizedMutation": True,
                  "baselineSha256": "reviewed"}
        if reviewed is not None:
            config["reviewedSavedExport"] = reviewed
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            save(root / "destination.json", config)
            save(root / "payload.json", payload)
            argv = ["scripts/plan.py", "api", action, "--config", str(root / "destination.json"),
                    "--payload", str(root / "payload.json"), "--run", str(root / "run"), "--label", action]
            with patch.dict(os.environ, {"TEST_TOKEN": "mock-secret"}, clear=False), \
                    patch.object(sys, "argv", argv), \
                    patch("runtime.transport.Client", side_effect=RuntimeError("reached transport")):
                import plan
                with self.assertRaises((ValueError, RuntimeError)) as stopped:
                    plan.main()
                return str(stopped.exception)

    def test_without_the_setting_a_schema_gap_stops_the_write(self):
        for action in ("create", "update"):
            with self.subTest(action=action):
                self.assertIn("PUBLIC_SCHEMA_VALIDATION", self.run_api(action, None, schema_gap()))

    def test_the_exact_reviewed_export_skips_the_schema_check(self):
        payload = schema_gap()
        for action in ("create", "update"):
            with self.subTest(action=action):
                self.assertEqual(self.run_api(action, definition_hash(payload), payload), "reached transport")

    def test_true_an_empty_value_or_another_exports_hash_is_refused(self):
        payload = schema_gap()
        other = definition_hash(pack(built()["raw"]))
        for action in ("create", "update"):
            for reviewed in (True, "", other):
                with self.subTest(action=action, reviewed=reviewed):
                    self.assertIn("reviewedSavedExport must be the baselineSha256",
                                  self.run_api(action, reviewed, payload))


if __name__ == "__main__":
    unittest.main()
