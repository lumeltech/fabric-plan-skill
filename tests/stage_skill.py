#!/usr/bin/env python3
"""Stage what ships: the skill folder, and optionally its evals, laid out as a skills repository expects.

    python tests/stage_skill.py --out DIR               # DIR/skills/<name>/ only
    python tests/stage_skill.py --out DIR --with-evals  # plus DIR/tests/evals/<name>*/ and its graders

The skill folder holds exactly the entries package-manifest.json lists under "skill-folder": the
instructions, guides, runtime and data an agent uses. The README, licence, manifests, unit tests,
CI and release notes stay in this repository. The eval runner and the manual eval workflow stage
through this tool, so an eval sees what a user would install and nothing else.

With --with-evals the output is a contribution tree: pass a skills-for-fabric checkout as --out, or
copy the result over one. Eval specs, rubrics and graders go under tests/evals/, outside the skill
folder, so an agent under evaluation cannot read them.

The staged skill folder is then checked: only the listed entries, no bytecode, and no public-mirror
forbidden literal. The literals come from the target repository's own policy file when --out holds
one (.github/config/public-content-policy.json); otherwise only this repository's eval-harness name
is checked. Exit 1 when the check finds anything.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY = Path(".github/config/public-content-policy.json")
# The eval harness this repository itself uses. Its name is on the public-mirror deny list, so it
# is the one literal worth checking even without the target repository's policy file.
LOCAL_FORBIDDEN = ("vally",)
BYTECODE = ("__pycache__", ".pyc", ".pyo")
def manifest():
    return json.loads((ROOT / "package-manifest.json").read_text(encoding="utf-8"))


def skill_name():
    return manifest()["package"]


def working_files(entries):
    """Files under the given entries that git tracks or would track, as repository-relative paths."""
    try:
        listed = subprocess.check_output(
            ["git", "ls-files", "-co", "--exclude-standard", "-z", "--", *entries],
            cwd=ROOT, stderr=subprocess.DEVNULL,
        ).decode().split("\0")
    except (OSError, subprocess.CalledProcessError):
        # No git here (an unpacked archive): take the folders as they are.
        listed = [
            path.relative_to(ROOT).as_posix()
            for entry in entries
            for path in ([ROOT / entry] if (ROOT / entry).is_file() else sorted((ROOT / entry).rglob("*")))
        ]
    return sorted(
        name for name in listed
        if name and (ROOT / name).is_file() and not any(mark in name for mark in BYTECODE)
    )


def copy_files(names, destination, strip=""):
    for name in names:
        target = destination / name[len(strip):]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    return len(names)

def shared_guidance():
    return working_files(manifest()["classification"]["shared-guidance"])


def stage(out, with_evals=False):
    """Write the skill folder (and its evals) under ``out`` and return the staged skill folder."""
    out = Path(out)
    name = skill_name()
    skill_dir = out / "skills" / name
    if skill_dir.exists():
        shutil.rmtree(skill_dir)
    copy_files(working_files(manifest()["classification"]["skill-folder"]), skill_dir)
    copy_files(shared_guidance(), out)
    if with_evals:
        evals = ROOT / "tests/evals"
        suites = sorted(p.name for p in evals.iterdir() if p.is_dir() and (p / "eval.yaml").is_file())
        folders = [f"tests/evals/{suite}" for suite in suites] + [f"tests/evals/_graders/{name}"]
        for folder in folders:
            if (out / folder).exists():
                shutil.rmtree(out / folder)
        copy_files(working_files(folders), out)
    return skill_dir


def forbidden_literals(out):
    """The target repository's public-mirror deny list when present, else the local harness name."""
    policy = Path(out) / POLICY
    if policy.is_file():
        entries = json.loads(policy.read_text(encoding="utf-8"))["globalForbiddenLiterals"]
        return tuple(entry["literal"].lower() for entry in entries)
    return LOCAL_FORBIDDEN


def check(skill_dir, literals=LOCAL_FORBIDDEN):
    """Return what would stop this folder shipping as a skill; an empty list means it is clean."""
    skill_dir = Path(skill_dir)
    allowed = {entry.rstrip("/") for entry in manifest()["classification"]["skill-folder"]}
    problems = [
        f"unexpected entry in the skill folder: {path.name}"
        for path in sorted(skill_dir.iterdir()) if path.name not in allowed
    ]
    paths = list(skill_dir.rglob("*"))
    shared = skill_dir.parent.parent / "common"
    if shared.exists():
        paths.extend(shared.rglob("*"))
    for path in sorted(p for p in paths if p.is_file()):
        root = skill_dir if path.is_relative_to(skill_dir) else skill_dir.parent.parent
        relative = path.relative_to(root).as_posix()
        if any(mark in relative for mark in BYTECODE):
            problems.append(f"bytecode in the skill folder: {relative}")
            continue
        try:
            text = path.read_text(encoding="utf-8").lower()
        except UnicodeDecodeError:
            continue
        for literal in literals:
            if literal in text or literal in relative.lower():
                problems.append(f"forbidden literal {literal!r} in {relative}")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="directory to stage into; created if missing")
    parser.add_argument("--with-evals", action="store_true",
                        help="also stage tests/evals/<name>*/ and its graders (a contribution tree)")
    args = parser.parse_args(argv)
    skill_dir = stage(args.out, args.with_evals)
    files = [p for p in skill_dir.rglob("*") if p.is_file()]
    print(f"staged {len(files)} files, {sum(p.stat().st_size for p in files) / 1024:.0f} KB, as {skill_dir}")
    problems = check(skill_dir, forbidden_literals(args.out))
    for problem in problems:
        print("PROBLEM", problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
