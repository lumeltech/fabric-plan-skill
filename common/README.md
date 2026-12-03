# Shared Fabric guidance (copy)

This folder is a copy of the `common/` folder of
[microsoft/skills-for-fabric](https://github.com/microsoft/skills-for-fabric). It is not
maintained here.

- **Why it is here:** `SKILL.md` links two of these documents for sign-in and token guidance by
  the path `../../common/`, which resolves in a skills repository. The copy lets a standalone
  package resolve the same links. This repository's staging tool places it beside `skills/` only
  when the target has no shared guidance of its own; it never writes into a skills repository.
- **Source:** the text matches that repository's `main` branch at commit
  `65902bae735bd5487fdecb80d2de2f45571dfa90`, its latest change to `common/` when this copy was
  checked on 3 December 2026. Seven files differ from it only in line endings or trailing spaces.
- **Licence:** Copyright (c) 2026 Microsoft Corporation, under the MIT licence in `LICENSE` in
  this folder. That licence covers these files only; the rest of this repository has its own.
- **Keeping it current:** do not edit these files. Replace the folder with the upstream one and
  update the commit above.
