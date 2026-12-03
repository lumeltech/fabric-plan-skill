"""The routing catalog and guides may name only public routes and shipped modules.

test_discovery.py already proves the catalog resolves to shipped guides,
registered commands and existing callables. This guards the other direction:
routing text must never invite an agent toward a route this skill cannot use.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Routing text may name only public Fabric REST routes and runtime modules this
# package ships. Prose may still say in words that a capability has no public route.
API_PATH = re.compile(r"/v1/[A-Za-z0-9_{}./-]*")
PUBLIC_PREFIXES = ("/v1/workspaces/", "/v1/connections/", "/v1/operations/")
MODULE = re.compile(r"\bruntime\.([a-z_]+)\b")
SHIPPED = {p.stem for p in (ROOT / "scripts/runtime").glob("*.py")}


def unsupported_references(text):
    paths = [p for p in API_PATH.findall(text) if not p.startswith(PUBLIC_PREFIXES)]
    modules = [m for m in MODULE.findall(text) if m not in SHIPPED]
    return paths + modules


GUIDE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\.md\b")
MARKDOWN_LINK = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
# The only documents outside this package that shipped text may link: the shared Fabric
# authentication guidance. SKILL.md links it by the relative path that resolves under skills/ in
# skills-for-fabric, where a blocking gate requires those two links; the README, which stays in
# this repository, links the repository-local copy.
SHARED_AUTH_TARGETS = {
    "SKILL.md": {"../../common/COMMON-CORE.md", "../../common/COMMON-CLI.md"},
    "README.md": {"common/COMMON-CLI.md"},
}
REFERENCE_LINK = re.compile(r"\]\(references/([A-Za-z0-9_-]+\.md)(?:#[^)\s]*)?\)")
GAPS = ROOT / "assets/catalog" / "api-contract-gaps.json"
# A gap entry says what is unavailable and what to use instead, never how a private surface works.
GAP_FIELDS = {"id", "status", "request", "use", "docs"}
PRIVATE_ARCHITECTURE = re.compile(
    r"workload|proxy|token exchange|(?:older|sibling|larger) package|rules[ -]engine|rules service|backend", re.I
)
CALLABLE = re.compile(r"\bruntime\.([a-z_]+)\.([A-Za-z_][A-Za-z0-9_]*)")


def shared_auth_link_names(source, text):
    result = set()
    for target in MARKDOWN_LINK.findall(text):
        path = target.partition("#")[0]
        if path in SHARED_AUTH_TARGETS.get(source, set()):
            result.add(path.rpartition("/")[2])
    return result


class RoutingCatalogBoundaries(unittest.TestCase):
    def test_catalog_names_no_private_route(self):
        text = (ROOT / "assets/catalog" / "module-routing.json").read_text(encoding="utf-8")
        self.assertEqual(unsupported_references(text), [])

    def test_guides_name_no_private_route(self):
        for path in sorted((ROOT / "references").glob("*.md")):
            with self.subTest(guide=path.name):
                self.assertEqual(unsupported_references(path.read_text(encoding="utf-8")), [])

    def test_shipped_text_points_only_at_bundled_guides(self):
        bundled = {path.name for path in (ROOT / "references").glob("*.md")}
        sources = {
            "assets/catalog/module-routing.json": (ROOT / "assets/catalog" / "module-routing.json").read_text(
                encoding="utf-8"
            ),
            "SKILL.md": (ROOT / "SKILL.md").read_text(encoding="utf-8"),
            "README.md": (ROOT / "README.md").read_text(encoding="utf-8"),
        }
        sources["assets/catalog/api-contract-gaps.json"] = GAPS.read_text(encoding="utf-8")
        for name, text in sources.items():
            with self.subTest(source=name):
                self.assertEqual(
                    set(GUIDE_NAME.findall(text))
                    - bundled
                    - shared_auth_link_names(name, text)
                    - {"SKILL.md", "THIRD-PARTY-NOTICES.md", "CONTRIBUTION.md"},
                    set(),
                )

    def test_gap_ledger_says_what_is_unavailable_and_what_to_use(self):
        gaps = json.loads(GAPS.read_text(encoding="utf-8"))
        # Lists of documents and modules that were left out of this package describe another
        # package, not this one, so the ledger carries capabilities only.
        self.assertEqual(set(gaps), {"version", "purpose", "policy", "capabilities", "statusLegend"})
        ids = [entry["id"] for entry in gaps["capabilities"]]
        self.assertEqual(len(ids), len(set(ids)))
        for entry in gaps["capabilities"]:
            with self.subTest(capability=entry["id"]):
                self.assertLessEqual(set(entry), GAP_FIELDS)
                self.assertTrue({"id", "status", "request", "use"} <= set(entry))
                self.assertIn(entry["status"], gaps["statusLegend"])
                self.assertNotRegex(json.dumps(entry), PRIVATE_ARCHITECTURE)

    def test_gap_ledger_and_catalog_name_only_callables_that_exist(self):
        # A removed or renamed function must not survive as a pointer in either machine-readable file.
        import importlib
        import sys

        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            for source in (GAPS, ROOT / "assets/catalog/module-routing.json"):
                named = CALLABLE.findall(source.read_text(encoding="utf-8"))
                self.assertTrue(named)
                for module, name in named:
                    with self.subTest(source=source.name, callable=f"runtime.{module}.{name}"):
                        self.assertTrue(hasattr(importlib.import_module("runtime." + module), name))
        finally:
            sys.path.pop(0)

    def test_every_catalog_action_names_a_command(self):
        # An action that offers only a callable leaves the agent to write Python against the
        # runtime. Every action names the command that runs it.
        catalog = json.loads(
            (ROOT / "assets/catalog" / "module-routing.json").read_text(encoding="utf-8")
        )
        missing = sorted(key for key, action in catalog["actions"].items() if not action.get("command"))
        self.assertEqual(missing, [])

    def test_skill_menu_and_catalog_route_to_the_same_guides(self):
        # Two routers ship: the guide menu in SKILL.md and the catalog behind `discover`. Both
        # must offer exactly the guides in references/, so neither can drift from the other.
        # The first equality also mirrors the skills-for-fabric rule that every reference is
        # linked from SKILL.md directly.
        bundled = {path.name for path in (ROOT / "references").glob("*.md")}
        menu = set(REFERENCE_LINK.findall((ROOT / "SKILL.md").read_text(encoding="utf-8")))
        catalog = json.loads(
            (ROOT / "assets/catalog" / "module-routing.json").read_text(encoding="utf-8")
        )
        routed = {guide["file"] for module in catalog["modules"] for guide in module["guides"]}
        self.assertEqual(menu, bundled)
        self.assertEqual(routed, bundled)


if __name__ == "__main__":
    unittest.main()
