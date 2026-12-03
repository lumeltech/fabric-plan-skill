# Contribution

Lumel Technologies Inc. wrote `fabric-plan-skill` and maintains it in its own development
repository. This file goes with every staged copy of the skill, so that its authorship, its licence
and the line between what a skills repository receives and what Lumel keeps stay with the skill.

## What a skills repository receives

- The skill folder, `skills/fabric-plan-skill/`: `SKILL.md`, `references/`, `scripts/` and
  `assets/`, as Lumel's staging tool writes them.
- The skill's evaluation specs, rubrics and graders under `tests/evals/`, in the folders named after
  the skill.
- The release notes for the pull request that adds the skill.

## What stays with Lumel

The development repository keeps the README, the unit tests and coverage checks, the staging tool,
continuous integration, the examples and fixtures that no command reads and no guide names, and the
history. A skills repository needs none of them to run or evaluate the skill.

## Licences

- **The skill's original code and guide text**, in the skill folder and its evaluation files: the
  MIT licence below, Copyright (c) 2026 Lumel Technologies Inc. That licence asks for this notice
  to stay with every copy.
- **Third-party code and data**: their own licences, listed in
  [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

## MIT License

Copyright (c) 2026 Lumel Technologies Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
