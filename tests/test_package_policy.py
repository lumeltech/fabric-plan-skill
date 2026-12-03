import argparse
import fnmatch
import hashlib
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC_GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
LARGE_NUMBER = re.compile(r"(?<![A-Za-z0-9])\d{16,20}(?![A-Za-z0-9])")
# Release-history tags such as "v29" or "(v10)"; API paths like "/v1/" are excluded.
VERSION_TAG = re.compile(r"(?<![/\w.])v\d{1,2}\b")
ISO_DATE = re.compile(r"\b20\d\d-[01]\d-[0-3]\d\b")
# Private PowerTable service route, request header and error-code family.
PRIVATE_DETAIL = re.compile(r"/v2/powertable|x-target-visual|\bPT_WB_\d+", re.I)
# Internal product source paths and source-line citations must not ship or enter regressions.
PRIVATE_SOURCE_DETAIL = re.compile(
    r"ap-(?:core|web-client)/|(?<![\w.])[\w./-]+\.tsx?:\d+(?:[-,]\d+)*", re.I
)
# Names of the product's internal services, components and feature switches. Each is spelled in
# two pieces so this file does not match its own rule.
INTERNAL_SERVICE = re.compile("|".join(("Jet" "Stream", "EPM" "Backend", "Xmla" "Client", "Pln" "_Core_")), re.I)
TEXT_SUFFIXES = {".md", ".json", ".py", ".yml", ".yaml", ".txt", ".cjs", ".js"}
# Paths .gitattributes keeps byte for byte (-text): the sha256-pinned schemas, the pinned lzutf8
# build and the copy of the enterprise common/ guidance. Every other tracked file is stored with LF.
BYTE_EXACT_COPIES = ("assets/schemas/**", "scripts/vendor/lzutf8/lzutf8.js", "common/**")
# Baseline after the chart-style AI-schema opt-in and removal of six unreachable/test-only
# helpers: bridge reconciliation, column-config reconciliation, a negative-variance fixture,
# Navigator target validation, Pivot selection and saved storage-link auditing. Guards that carry
# product knowledge stayed and are advertised as catalog symbols or recorded in the gaps ledger.
# Blank create, rename and delete were removed from plan_operation, and the AI-schema chart
# styling channel from chart_styling: plan-cli owns those item lifecycle writes in
# skills-for-fabric, and chart styling keeps only the switch-free data-label channel.
# +3 modules for the restored blend capability: runtime.blend, runtime.attribute_formulas and
# runtime.formula_intent. construct writes attribute columns, discover reports a matched formula
# pattern, and construct-native builds the four mapping kinds; planning_blend returns the blend
# part and its assignment for the composition the blend guide describes.
# +76 lines for saved-export readback in runtime.authoring_flow: contains and verify_authored give
# the generic authored-meaning check the per-surface auditors deliberately leave out, with decimal
# comparison so an exact-number export matches an authored float. No module and no subcommand was
# added; check-import-contract --readback reaches the callable and the routing catalog advertises it.
# +162 lines for saved dashboard geometry readback: capture_geometry and audit_geometry in
# runtime.public_alignment (+141) compare a saved export with the placement a run reviewed, which no
# create-time check can do once the construction object is gone, and provision writes that baseline
# (+5 in runtime.workflow). The remaining +16 make the comparison survive a recorded file: coordinates
# canonicalize to Decimal so a saved-then-reloaded baseline still matches, a page with two declared
# owners is refused rather than resolved by sheet order, and non-finite or collapsed rectangles become
# findings. No module and no subcommand was added; audit-definition reaches both callables and the
# routing catalog advertises them.
# +72 lines for the public Everyone Home transfer: place_home, published_home, home_content_matches
# and require_published_home in runtime.home_fit (+57) write the authored layout into
# almHomeLayout.roles and read it back, because the public definition carries that content and no
# create-time check could otherwise confirm it survived. build_application places it (+2),
# validate normalizes both object-form Home fields the pinned schema types as strings (+3),
# application_defaults refuses a placed layout that no longer matches the authored one (+5) and
# workflow separates published Everyone content from unpublished role-specific content (+5). No
# module and no subcommand was added; audit-definition --home reaches the readback and the routing
# catalog advertises the callables.
# +39 lines for the saved Home read inside the create flow. home_readback in runtime.workflow (+25, including
# the branch that records the outcome) exports the created Plan once through the public getDefinition route
# and compares what the target stored with the layout that was authored for Everyone, because placement in
# the create request is not evidence of storage. acceptance.json's home.persistence then reads
# present-in-saved-read, not-in-saved-read, read-failed, or not-applicable for a role-specific request that
# has nothing published to read, and the finding carries the resumable path. runtime.transport gains
# fresh_export (+3), the one-label-per-attempt shape its update baseline already used, so a retry re-reads
# the target instead of replaying a cached response. runtime.home_fit gains a value-form comparison (+11):
# a saved export decodes exact numbers as Decimal while an authored or --home layout holds floats, and
# reporting a layout the target kept as one it lost is worse than the number-form difference it replaces.
# No module, subcommand or route was added; audit-definition --home stays the standalone check of any export.
# +2 lines: provision names a missing or blank destination "name" instead of failing on a bare KeyError.
# +17 lines: discover returns the top 3 ranked matches unless --limit or --all asks for more, and drops
# repeated guides, operations and callables, so a broad request no longer prints every module at once.
# +33 lines for extracting publish_application with its own literal authorization, name,
# structural/schema and dashboard checks, plus destination/content resume protection.
# Attributes now survive scope analysis and require matching content; transport distinguishes
# an explicitly excluded Fabric host. Unrequested empty InfoBridge parts and their schema
# bypass are removed. No module, command or route was added.
# +6 lines: the published aggregation names are the ones the bundled Planning/Properties schema
# enumerates, so aliases now fold toward min/max instead of away from them, and validate_plan refuses
# an assignment whose aggregationType is outside that enum instead of importing an unreconcilable ID.
# +6 lines: validate_plan's enum check now also covers the assignments a filter card nests in
# superFilterAssignments, which the bundled schema declares as the same PivotAssignment definition (+3,
# the citation included). The published five-name set moved to runtime.identity.SOURCE_AGGREGATIONS so
# four modules stop restating the tuple (-1, name length is free), and the bridge-consumer guard now
# records why it stays narrower than that enum (+2).
# +20 lines: validate.public_schema_view normalizes reviewed native DataInput extensions emitted by
# runtime.input_factories and accepted by Fabric (LongText, nullable prevent_null, extended text
# field_validation/roll_up_delimiter, MultiSelect/Person/Checkbox/Simulation, Boolean data_type,
# and VisualColumn.Formula) while keeping malformed or unknown shapes as schema-conflicts.
# +4 lines: planning_integrity._names folds brownfield aggregationType aliases (min/max/avg)
# to the live product vocabulary (minimum/maximum/average) during repair while keeping existing
# measure IDs intact.
# +11 lines: restore the live product vocabulary (minimum/maximum) in identity.py and
# normalize minimum/maximum -> min/max only inside validate.public_schema_view for the stale
# pinned Planning/Properties schema.
# +123 lines: resolve and validate native From Sheets source IDs only at the new-create
# boundary, including nested filter cards, without changing measure IDs or retained bytes.
# Reuse the fresh Home export for authored-field/schema and saved-geometry acceptance,
# reporting service-added schema gaps separately. Validate tagged editable Forecast defaults
# on the checking copy, with lossless decimal constants and explicit create-only readback.
# No module, subcommand or route was added.
# +9 lines: enforce the shared blend graph check at public-write and saved-readback
# boundaries, including recursively nested typed BlendMeasure references.
# The one-pass connected recipe composer adds one module and a complete linked/formula/commentary
# delivery graph; package growth beyond this explicit capability still fails the ratchet.
# +78 lines: guard Blend/From Sheets against duplicate dimension/filter columnName collisions,
# include and remap visualId on Analytics+ From Sheets filter sort descriptors, omit measureGuid
# on Analytics+ Visual comparison bindings, and assign sequential From Sheets orders in recipes.
# +29 lines: complete Planning From Sheets cards/customSource/auto defaults/aggregation in
# usecase_composer, enforce Planning From Sheets hygiene in planning_integrity, normalize create-time
# reactiveVisualProperties in verify_authored, and preserve TMDL calculated columns in current_model.
# +75 lines: report From Sheets source-cache prerequisites upstream-first, including hidden
# owners, in definition audits, saved verification and publication summaries. Reuse the
# blend owner catalog; no cache-initialization route, module or subcommand was added.
# +40 lines: include consumed reusable blend sources in cache prerequisites, validate their
# graph before publication, and retain an unverified phase in both delivery paths even when
# Home readback fails. Reuse create-only identity normalization for saved geometry as well
# as authored fields; no public route, module or command was added.
# +32 lines: five construct-native request kinds (blend-from-visuals, attribute-refs,
# dimension-hash, home-layout and query-fields) so a guide runs a command where it showed
# Python to write. Five more kinds (visual-type, chart-theme, plan-theme, chart-style and
# chart-filter-audit) map existing callables and add no line. Discovery ties resolve in the catalog's
# recorded order, so module ids can be renamed without reordering results, and the transport
# reads the telemetry name from the SKILL.md front matter. No module or subcommand was added.
# +Blend snapshot module and guardrails, ported from Lumel's agentic build (Lumel's own code).
# +93 lines: the application-baseline profile. A spec that names it is built with the house
# baseline exactly as before; without it, build and provision write only what the spec declares,
# a dashboard has a navigator only on request, and product_font takes the baseline's Arial out.
# No module or subcommand was added.
# +3 over that ceiling (+40 lines in all): the api command's destination checks in the transport,
# validate_destination, model_reference_guard and reject_duplicate_plan_name, so a create or update
# with a malformed destination, the wrong semantic model or an existing Plan name is refused first.
# +5 lines: validate_plan refuses a PowerTable source without its schema, table, database, host or
# connection, and a PowerTable sheet without a source visual.
# -1 module, -38 lines, -1 subcommand: the deferred-connection flow (prepare-maintenance and
# runtime.maintenance_shells) is removed, because a sheet-only PowerTable no longer validates.
# -3 lines: powertable_factory.existing_source, an alias of the powertable-source kind's
# source_request, is removed. The api command gains a sql-definition action, no subcommand: it runs
# the public SQL database definition read (runtime.sql_definition.read_sql_project), which shipped
# only as a library function, and parses one table's CREATE TABLE script when --schema and --table
# name it. Seven construct-native
# kinds give the test-only blend snapshot checks, chart description, recipe catalog, native capture
# audit and registered-measure resolver commands; they map existing callables and add no line.
RUNTIME_CEILINGS = {"modules": 76, "lines": 11743, "subcommands": 48}


def cli_subcommands():
    """Map each plan.py subcommand to the summary it advertises in `plan.py -h`."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from plan import build_parser
    finally:
        sys.path.pop(0)
    subparsers = next(
        action for action in build_parser()._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    return {action.dest: (action.help or "") for action in subparsers._choices_actions}


def shipped_guides():
    return sorted((ROOT / "references").glob("*.md")) + [ROOT / "SKILL.md", ROOT / "README.md"]


def prose_lines(path):
    """Yield numbered lines outside fenced code, where sample data may carry dates."""
    fenced = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            yield number, line


def double_encoded_runs(text):
    """Runs of UTF-8 bytes that were decoded as Windows-1252, such as an encoded multiplication sign."""
    runs = []
    for run in re.findall(r"[^\x00-\x7f]+", text):
        try:
            repaired = run.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if repaired != run:
            runs.append(run)
    return runs


class PackagePolicyTests(unittest.TestCase):
    def test_guides_carry_no_release_history_or_dated_evidence(self):
        findings = [
            f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()[:80]}"
            for path in shipped_guides()
            for number, line in prose_lines(path)
            if VERSION_TAG.search(line) or ISO_DATE.search(line)
        ]
        self.assertEqual(findings, [])

    def test_shipped_text_names_no_private_service_detail(self):
        sources = shipped_guides() + sorted((ROOT / "assets/catalog").glob("*.json"))
        findings = [
            path.relative_to(ROOT).as_posix()
            for path in sources
            if PRIVATE_DETAIL.search(path.read_text(encoding="utf-8"))
        ]
        self.assertEqual(findings, [])

    def test_runtime_and_tests_name_no_private_product_source(self):
        sources = sorted((ROOT / "scripts/runtime").rglob("*.py")) + sorted(
            (ROOT / "tests").rglob("*.py")
        )
        findings = [
            f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()[:80]}"
            for path in sources
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if PRIVATE_SOURCE_DETAIL.search(line)
        ]
        self.assertEqual(findings, [])

    def test_tracked_text_names_no_internal_service(self):
        # A public skill says "the product" or "the service". The names of internal services
        # and components stay out of every tracked file, release notes included.
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT, text=False
        ).decode().split("\0")
        findings = [
            f"{name}:{number}"
            for name in tracked
            if (ROOT / name).suffix in TEXT_SUFFIXES and (ROOT / name).is_file()
            for number, line in enumerate((ROOT / name).read_text(encoding="utf-8").splitlines(), 1)
            if INTERNAL_SERVICE.search(line)
        ]
        self.assertEqual(findings, [])

    def test_tracked_text_has_no_double_encoded_characters(self):
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT, text=False
        ).decode().split("\0")
        findings = {}
        for name in tracked:
            path = ROOT / name
            if path.suffix in TEXT_SUFFIXES and path.is_file():
                runs = double_encoded_runs(path.read_text(encoding="utf-8"))
                if runs:
                    findings[name] = runs[:3]
        self.assertEqual(findings, {})

    def test_tracked_text_is_stored_with_lf_line_endings(self):
        rules = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
        self.assertIn("* text=auto eol=lf", rules)
        self.assertEqual(
            [rule for rule in rules if rule.endswith(" -text")],
            [f"{pattern} -text" for pattern in BYTE_EXACT_COPIES],
        )
        # `git ls-files --eol` reports the stored (index) line endings first, as i/crlf or i/mixed.
        # The check reads what git stores, not the working tree, so a Windows editor's CRLF in a
        # checkout whose stored text is LF does not fail it.
        listing = subprocess.check_output(
            ["git", "ls-files", "--eol", "-z"], cwd=ROOT, text=False
        ).decode().split("\0")
        stored_crlf = [
            name
            for info, _, name in (entry.partition("\t") for entry in listing if entry)
            if info.split()[0] in ("i/crlf", "i/mixed")
            and not any(fnmatch.fnmatchcase(name, pattern) for pattern in BYTE_EXACT_COPIES)
        ]
        self.assertEqual(stored_crlf, [])

    def test_vendored_lzutf8_matches_its_recorded_hashes(self):
        folder = ROOT / "scripts/vendor/lzutf8"
        recorded = json.loads((folder / "provenance.json").read_text(encoding="utf-8"))["files"]
        self.assertEqual(
            {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in recorded},
            recorded,
        )

    def test_contribution_notice_carries_the_licence_into_the_skill_folder(self):
        # A skills repository receives the skill folder, not this repository's LICENSE. The
        # contribution notice in assets/ carries the same licence text, so the two cannot drift,
        # and the third-party notices point to it for the skill's own code.
        notice = (ROOT / "assets/CONTRIBUTION.md").read_text(encoding="utf-8")
        licence = (ROOT / "LICENSE").read_text(encoding="utf-8").split("\n", 1)[1]
        self.assertIn(" ".join(licence.split()), " ".join(notice.split()))
        self.assertIn("Lumel Technologies Inc.", notice)
        self.assertIn(
            "(CONTRIBUTION.md)",
            (ROOT / "assets/THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8"),
        )

    def test_manifest_covers_public_package_roots(self):
        manifest = json.loads((ROOT / "package-manifest.json").read_text())
        required = {"scripts/runtime/", "references/", "assets/fixtures/", "assets/schemas/", "scripts/tools/", "scripts/vendor/"}
        self.assertTrue(required <= set(manifest["classification"]["runtime-required"]))
        for path in manifest["retained-unreferenced-assets"]:
            if "*" in path:
                self.assertTrue(list(ROOT.glob(path)), path)
            else:
                self.assertTrue((ROOT / path).is_file(), path)

    def test_no_tracked_bytecode_or_private_workspace_content(self):
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT, text=False
        ).decode().split("\0")
        forbidden = tuple(
            path for path in tracked
            if path.endswith((".pyc", ".pyo"))
            or any(marker in path for marker in ("__pycache__", "_brief/", "_build/", "_samples/"))
        )
        self.assertEqual(forbidden, ())

    def test_package_excludes_maintainer_and_contribution_metadata(self):
        manifest = json.loads((ROOT / "package-manifest.json").read_text())
        excluded = set(manifest["classification"]["excluded-from-package"])
        self.assertTrue({".trail/", ".changeset/", ".github/", "build/"} <= excluded)

    def test_reference_markdown_is_bounded_and_machine_data_is_elsewhere(self):
        limit = json.loads((ROOT / "package-manifest.json").read_text())[
            "limits"]["references_markdown_max_bytes"]
        oversized = [
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "references").glob("*.md")
            if path.stat().st_size > limit
        ]
        self.assertEqual(oversized, [])
        # skills-for-fabric layout: references/ holds markdown only; data lives in assets/.
        self.assertEqual([p.name for p in (ROOT / "references").iterdir() if p.suffix != ".md"], [])
        self.assertTrue((ROOT / "assets/preservation-manifest.json").is_file())

    def test_skill_markdown_stays_within_the_enterprise_token_gate(self):
        # SKILL.md loads on every use of the skill, so it carries decisions, not procedures;
        # procedures belong in the guide that owns them. The limit is the skills-for-fabric
        # quality checker's own: it warns above 8,000 tokens and blocks above 15,000. The count
        # here is that checker's fallback estimate (four characters a token), so the test needs
        # no tokenizer. It replaces an 11,000-byte cap that left no room for the sections that
        # repository requires: Prerequisite Knowledge, Mode selection and Terminal write.
        limit = json.loads((ROOT / "package-manifest.json").read_text())["limits"][
            "skill_markdown_max_tokens"
        ]
        tokens = len((ROOT / "SKILL.md").read_text(encoding="utf-8")) // 4
        self.assertLessEqual(tokens, limit)

    def test_request_examples_use_deterministic_synthetic_id_ranges(self):
        examples = [
            ROOT / "assets/examples/planning-presentation.request.json",
            ROOT / "assets/examples/measure-display.request.json",
            ROOT / "assets/examples/five-usecases/destination.example.json",
        ]
        for path in examples:
            relative = path.relative_to(ROOT)
            text = path.read_text()
            for identifier in SYNTHETIC_GUID.findall(text):
                self.assertTrue(
                    identifier.lower().startswith(
                        ("f0000000-0000-4000-8000-", "10000000-0000-4000-8000-")
                    ),
                                f"{relative}: non-synthetic UUID {identifier}")
            for identifier in LARGE_NUMBER.findall(text):
                self.assertTrue(
                    identifier.startswith(("100000000000000", "200000000000000")),
                                f"{relative}: non-synthetic numeric identity")

    def test_cli_sums_up_every_command_uniquely(self):
        # An agent picks a subcommand from this text, so it must be present and must differ
        # from every other command's summary.
        subcommands = cli_subcommands()
        findings = sorted(name for name, summary in subcommands.items() if not summary)
        summaries = {}
        for name, summary in subcommands.items():
            summaries.setdefault(summary, []).append(name)
        findings += sorted(", ".join(sorted(names)) for names in summaries.values() if len(names) > 1)
        self.assertEqual(findings, [])

    def test_runtime_stays_within_its_frozen_budget(self):
        # Nothing in the runtime is dead, so growth needs an argument: raise a ceiling only in
        # a pull request that says which capability needed the room.
        modules = sorted((ROOT / "scripts/runtime").glob("*.py"))
        actual = {
            "modules": len(modules),
            "lines": sum(len(path.read_text(encoding="utf-8").splitlines()) for path in modules),
            "subcommands": len(cli_subcommands()),
        }
        over = [
            f"{label}: {count} > {RUNTIME_CEILINGS[label]}"
            for label, count in actual.items()
            if count > RUNTIME_CEILINGS[label]
        ]
        self.assertEqual(over, [])


if __name__ == "__main__":
    unittest.main()
