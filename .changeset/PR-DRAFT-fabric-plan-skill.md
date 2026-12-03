audience: public

### Added

- **`fabric-plan-skill`** -- new skill that builds, validates, creates and updates Microsoft Fabric
  Plan definitions from a semantic model and a business spec, using only the public Fabric Plan API.
  - Planning sheets with typed inputs, formulas, forecasts, roll-forward balances, totals and
    measure hierarchies.
  - Connected planning: InfoBridge sources and mappings, values reused across sheets, and blends
    that roll several sheets up into one.
  - PowerTables with product column defaults, lookups, row access, forms and automations.
  - Dashboards inside the Plan: IBCS charts and pages, conditional formatting, page navigation and
    a Home page.
  - An optional house profile adds a Home page, a dashboard with page navigation for every
    Planning sheet and Arial text; without it, a Plan holds what was asked for.
  - Every workspace write needs explicit authorization for a named destination, rechecks the
    reviewed baseline and reads the saved definition back.
  - Creating an empty Plan, renaming, deleting and narrating visuals stay with `plan-cli`.
