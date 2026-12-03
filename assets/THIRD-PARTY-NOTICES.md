# Third-party notices

This skill ships third-party code and data beside its own. Each item below keeps its own licence;
the licence of this package covers only the package's original code and guide text.

## lzutf8

- **What:** `scripts/vendor/lzutf8/lzutf8.js`, the unmodified library file from the npm package
  `lzutf8` 0.6.3. The runtime uses it to read and write LZ-UTF8 compressed payloads inside a Plan
  definition.
- **Licence:** MIT. Copyright (c) 2014-2018, Rotem Dan. The full text is in
  `scripts/vendor/lzutf8/LICENSE.txt`.
- **Provenance:** `scripts/vendor/lzutf8/provenance.json` records the source archive, its
  integrity value and the sha256 of each vendored file.

## xxHash

- **What:** `scripts/runtime/identity.py` contains a Python translation of the seed-zero XXH3-64
  function from xxHash v0.8.3 (`xxhash.h`). `assets/fixtures/xxh3-vectors.json` holds check values
  for that translation.
- **Licence:** BSD 2-Clause. Copyright (c) 2012-2023 Yann Collet. The licence text is reproduced
  at the top of `scripts/runtime/identity.py`.
- **Upstream:** <https://github.com/Cyan4973/xxHash>

## Fabric Plan definition schemas

- **What:** the JSON schemas in `assets/schemas/`, published by Microsoft under
  `https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/`. They are
  byte-for-byte copies; `assets/schemas/manifest.json` records each source address, the retrieval
  time and the sha256 the runtime checks before it uses a schema.
- **Licence:** the schema files carry no licence text of their own. Microsoft maintains the same
  schemas in the `microsoft/json-schemas` repository on GitHub, which is under the MIT licence.

## Arial glyph widths

- **What:** `assets/fixtures/arial-header-metrics.json` holds the advance widths of Arial
  characters at four sizes, measured through Windows GDI, so header cells can be sized on other
  platforms. It contains measurements only: no font file, outline or hinting data.
- **Notice:** Arial is a trademark of The Monotype Corporation.

## IBCS

- **What:** the IBCS guides summarize concepts of the International Business Communication
  Standards in their own words. No Standards text, figure or table is reproduced, and the chart
  colors and patterns are values from the product's own IBCS chart theme.
- **Notice:** the IBCS® Standards are published under the Creative Commons Attribution
  Share-Alike 4.0 International licence. IBCS® is a registered trademark of the IBCS Institute.
