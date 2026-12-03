#!/usr/bin/env python3
"""Report pinned Plan schemas that no longer match what the publisher serves.

assets/schemas/manifest.json pins each schema by sha256, and the runtime refuses a schema file
whose hash differs. The pins therefore never change on their own; they go stale when the
publisher changes a schema, and nothing in the package notices. This check fetches each pinned
URL and compares hashes. It writes nothing: when it reports drift, refresh the pins with
scripts/tools/refresh-schemas.cjs and review the diff.

Exit 0: every pinned schema matches. Exit 1: drift. Exit 2: a schema could not be checked.
"""
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "assets/schemas/manifest.json"
# The same host rule the refresh tool applies before it downloads anything.
PUBLISHER = "https://developer.microsoft.com/json-schemas/fabric/"


def fetch(url, timeout=30):
    """Return the publisher's bytes for one schema, or None when it does not publish it."""
    request = urllib.request.Request(url, headers={"User-Agent": "schema-drift-check"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def compare(manifest, fetch=fetch):
    """Compare every manifest entry with the publisher and return (drift, unchecked) messages."""
    drift, unchecked = [], []
    for entry in manifest["schemas"]:
        url = entry["url"]
        if not url.startswith(PUBLISHER):
            unchecked.append(f"{url}: not on the approved schema host")
            continue
        try:
            body = fetch(url)
        except (OSError, ValueError) as error:
            unchecked.append(f"{url}: {error}")
            continue
        pinned = entry.get("status") == "downloaded"
        if body is None:
            if pinned:
                drift.append(f"{url}: pinned as {entry['file']}, no longer published")
        elif not pinned:
            drift.append(f"{url}: recorded as unavailable, now published")
        elif hashlib.sha256(body).hexdigest() != entry["sha256"]:
            drift.append(f"{url}: differs from the pinned {entry['file']}")
    return drift, unchecked


def main():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    drift, unchecked = compare(manifest)
    for line in drift:
        print("DRIFT", line)
    for line in unchecked:
        print("UNCHECKED", line)
    print(
        f"{len(manifest['schemas'])} schemas pinned on {manifest['retrievedAt'][:10]}: "
        f"{len(drift)} drifted, {len(unchecked)} unchecked"
    )
    return 1 if drift else 2 if unchecked else 0


if __name__ == "__main__":
    sys.exit(main())
