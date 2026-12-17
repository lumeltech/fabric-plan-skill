<!-- Mode reference for the `plan-cli` skill. Loaded on demand from `SKILL.md` when the request adds a PowerTable sheet that shows an existing table of a Fabric SQL database. -->

> **PRE-MUTATION REQUIREMENTS GATE (mandatory)**
> Before the write, the request must identify the workspace and the Plan, the
> Fabric SQL database (its workspace and item), the existing table (schema and
> name), the FabricSql connection the user chose, and the new sheet's name. Row add,
> update and delete stay off (a read-only table) unless the user asks for them. If
> any of these is missing or ambiguous, such as "add my employee table" with no
> database, or no connection named, ask one clarifying question and stop before any
> write. Never pick a connection for the user, even when only one is listed. A
> request that names them IS the confirmation: echo the Plan `displayName` + `id`,
> the sheet name, `schema.table`, the database, the connection and the row
> settings, then make the single write.

# plan-cli PowerTable -- show an existing SQL table on a new sheet

> **Scope**: adds one **PowerTable** sheet to a Plan, bound to a table that already
> exists in a Fabric SQL database, through a FabricSql connection the user chose. It
> sets only whether Plan users may add, update and delete rows. It never creates,
> alters or drops a table, never reads or writes rows itself, and never sets up
> automations, approvals, user-specific row access or arbitrary column formats.
> Lookups (chains and repair), source-label repair, deferred sheets and partial
> form configuration follow the PowerTable extensions reference in SKILL.md. It
> does not import from files, templates or semantic models (no public route was
> verified). To make a new table, the SQL database's own tools (the `sqldb-cli`
> skill) create it first; then this flow binds it.
>
> **Permissions**: Update Definition on the Plan needs read/write and
> `Item.ReadWrite.All`. Get SQL Database Definition needs read and write on the
> database (`SQLDatabase.ReadWrite.All` or `Item.ReadWrite.All`); List Connections
> needs `Connection.Read.All`. Uses the existing `az`
> sign-in; if a token call fails, ask the user to sign in.

## Contents

- [What a PowerTable sheet is](#what-a-powertable-sheet-is)
- [The flow](#the-flow)
- [The spec](#the-spec)
- [Columns](#columns)
- [Change row access](#change-row-access)
- [Verify with a readback](#verify-with-a-readback)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [Must / Prefer / Avoid](#must--prefer--avoid)
- [Examples](#examples)

---

## What a PowerTable sheet is

A `POWERTABLE` sheet holds one `POWERTABLE` visual (`visualType` 30) whose parts
describe the table:

| Part | Holds |
|---|---|
| `source.json` | The connection id, the database (`sqlTargetArtifact`: artifact id, `SQLDbNative`, workspace id; `dbHost`, `dbName`), `schemaName`, `tableName`, `creationMode` 2 (an existing table) |
| `columnConfigs.json` | One record per table column: SQL metadata (`dbMeta`), display type, mandatory, editable |
| `sourceSettings.json` | `ROW_ADD`, `ROW_UPDATE`, `ROW_DELETE`, each on or off |
| `properties.json` | The grid's look and its column order (`manageMeasures`) |
| `sheets/<id>/sheet.json` | The sheet canvas |

The database is identified by `sqlTargetArtifact`, not by the connection:
FabricSql connections all have the path `FabricSql`, so a connection doesn't name a
database.

> **Observed, not documented (Dec 2026).** On a probe Plan, a sheet built in this
> shape saved, and the editor showed the table (83 rows, 7 columns: INT as Number,
> BIT as Checkbox, VARCHAR as Text) with Save greyed out while rows were off. The
> service dropped `appDBconnection` and the sheet `order` from `definition.json`
> and added each column's `sourceId`; on first open the editor added
> `maxLength`, `uniqueConstraintName` and the row count. The script writes the
> saved shape. The [Plan definition](https://learn.microsoft.com/rest/api/fabric/articles/item-management/definitions/plan-definition)
> reference lists these parts but not their content. Turning rows on was not
> tried in that initial probe; subsequent access probes exposed Insert Row and
editable cells (database submission remains separately verified).

## The flow

1. **Resolve the Plan.** Echo the Plan `displayName` and `id`.
2. **Resolve the database.** List the workspace's items of type `SQLDatabase` and
   match the name exactly. Only a Fabric SQL database is supported.
3. **List its tables** (read-only), in a new folder:
   `python3 <skill>/scripts/plan_powertable.py tables --workspace <id> --database <id> --out
   tables.json`. It prints each table, its primary key and whether it can be bound.
   On exit `3`, rerun with `--operation <id>`; never send it again.
4. **List the connections** (read-only): `python3 <skill>/scripts/plan_powertable.py
   connections --out connections.json` prints your FabricSql connections and your
   role on each. If the user hasn't named one, show the list and ask. A connection
   whose role isn't `Owner` was shared with the user: confirm they may use it here.
5. **Get the Plan definition, once:** `python3 <skill>/scripts/plan_chart.py getdef
   --workspace <id> --plan <id> --out getdef.json`.
6. **Build:** `python3 <skill>/scripts/plan_powertable.py add --definition getdef.json
   --tables tables.json --connections connections.json --spec table.json --out
   body.json`. Fix any error it prints. Never edit `body.json`.
7. **Confirm and send once:** echo the sheet, table, database, connection and row
   settings, then `python3 <skill>/scripts/plan_chart.py update --workspace <id> --plan <id>
   --body body.json`. On exit `3`, rerun with `--operation <id>`.
8. **Read back** (below).

## The spec

```json
{ "sheet": "Employees",
  "database": { "workspace": "<workspace id>", "id": "<SQL database id>" },
  "schema": "dbo", "table": "employee",
  "connection": "<connection id or exact name>",
  "rows": { "add": false, "update": false, "delete": false } }
```

| Key | Takes |
|---|---|
| `sheet` | The new sheet's name; must differ from every sheet in the Plan |
| `database` | The SQL database's workspace id and item id; must match `tables.json` |
| `schema`, `table` | An existing table from `tables.json` (`schema` defaults to `dbo`) |
| `connection` | The id or exact name of a FabricSql connection from `connections.json` that the user chose |
| `rows` | Optional. `add`, `update`, `delete`: `true` lets Plan users change rows of the SQL table. All default to `false`: a read-only table |

Rows on means users change the real SQL table through that connection. Say so
when the user turns any of them on.

## Columns

Every table column is shown, in table order, with the type the editor gives it:

| SQL type | Shown as |
|---|---|
| `int`, `bigint`, `smallint`, `tinyint` | Number |
| `bit` | Checkbox |
| `varchar`, `char`, `nvarchar`, `nchar` | Text |
| `decimal`, `numeric` (two decimals), `float`, `real` (one decimal) | Decimal |
| `date` | Date |
| `datetime`, `datetime2`, `smalldatetime` | Date and time (user's local time) |

These match editor-saved PowerTables and showed correctly on a probe Plan (Dec 2026).
A primary-key or NOT NULL column is mandatory; an identity column is read-only.
Tables are refused (the `tables` output says why) when they have no primary key,
a primary key of several columns, a computed column, or a column of another type
(such as `rowversion`, `time`, `uniqueidentifier` or `money`, not verified yet).

## Change row access

For an existing sheet, use `plan_powertable.py access --definition def.json
--spec access.json --out body.json`:

```json
{"sheet": "Employees", "rows": {"add": true, "update": true, "delete": false}}
```

Only the named actions change. Existing audiences and settings are preserved.
When an enabled action has no audience, the command supplies **All users**:
this means all users with access to this PowerTable, not a row-filtering policy.
New delete access uses hard deletion. Echo these effects before Update Definition.
To repair enabled actions missing audiences, explicitly request that repair and
give `{"sheet": "Employees"}` without `rows`. Do not repair access incidentally.
Seen live (December 2026): an update sent with an enabled action's audience
removed came back with All users restored by the service, so `access` then had
nothing to repair; the repair matters for Plans saved by other tools.
Specific users, groups and custom row filters are not authored here.

The command reports `out: null` if nothing changes: do not upload an old body.
Otherwise send its body once, read back and run `check`. On the probe Plan,
enabled access exposed **Insert Row** and editable cells; saving a database row
was not part of that check. The command itself sends no SQL or row writes.

## Verify with a readback

Before the update of an existing PowerTable sheet, run `check --definition
body.json --base getdef.json`: it fails when the body would change or drop the
saved automations, approvals or forms.

Run `getdef` again (once, to `readback.json`), then `python3
<skill>/scripts/plan_powertable.py check --definition readback.json`. Confirm:

- `check` prints `ok`: the parts exist, the source names the database, a column is
  the primary key, every column shares the source id and is in the column order,
  and each row setting is on or off for an audience;
- the readback lists the new sheet.

Report the sheet, the table and the row settings. Say the rows show when the
sheet opens; don't quote row counts or values.

## Errors and troubleshooting

| Symptom | Fix |
|---|---|
| `table … is not in the database` | Use a table from the list it prints. To create a table, use the SQL database's own tools first |
| `has no primary key` / `one-column key` | The table can't be bound yet; say why |
| `columns of types not verified yet` | Say which columns; only the types above are supported |
| `connection … matched 0` | Show the user's FabricSql connections and ask which one |
| `--tables lists database …` | Run `tables` for the database in the spec |
| `a sheet named … already exists` | Pick another name |
| `unknown PowerTable spec keys` | Use only the add keys here; lookups and form candidates have separate commands in the extension reference |
| `tables` exit `3` | The definition read is still running; rerun with `--operation <id>` |
| Readback misses the sheet | It did not save; report it, don't claim success |

## Must / Prefer / Avoid

### Must

- **Build only with `plan_powertable.py add` or `access`,** one update per request, and run
  `check` on the readback before reporting.
- **Use the connection the user named,** from their own list; ask when none is named.
- **Echo** the table, database, connection and row settings before the write.

### Prefer

- **Read-only** (all rows off) unless the user asks to edit rows.
- **One request, one table.**

### Avoid

- **Creating or changing a table, or writing rows** from this skill.
- **Picking a connection,** or using a connection the user says belongs to
  someone else without their confirmation.
- **Automations, approvals, custom row access and imports:** say they
  aren't supported yet. Do not promise form submission from a saved definition.
- **Hand-edited `columnConfigs.json`, `source.json` or `sourceSettings.json`.**

## Examples

### Example 1: a read-only table

**Prompt:** "Add a sheet Employees to Budget 2027 showing dbo.employee from the
HR database, with my FabricSql connection 'FabricSql HR'."

**Flow:** resolve the Plan and the database; `tables`; `connections`; `getdef`;
spec with rows off; `add`; echo (read-only); one update; readback; `check`.

### Example 2: editable rows

**Prompt:** "Same table, but let planners add and update rows."

**Flow:** `rows` `add` and `update` true; echo that users will change the SQL table
itself; one update; readback; `check`.

### Example 3: create a table

**Prompt:** "Create a Targets table in the HR database and show it on a sheet."

**Flow:** creating a table is a database write, not a Plan change. Send nothing;
say the table must be created first with the SQL database's tools (the `sqldb-cli`
skill), then this flow binds it.

### Example 4: someone else's connection

**Prompt:** "Use Priya's connection for the employee table."

**Flow:** run `connections`; don't choose one. Ask the user which of their listed
connections to use and confirm they may use it for this Plan.

### Example 5: no connection named

**Prompt:** "Add dbo.employee from the HR database to Budget 2027."

**Flow:** run `connections`, show the names and roles, and ask which one. Send
nothing until the user picks.

### Example 6: unsupported columns

**Prompt:** "Show dbo.Events on a sheet." (it has a `rowversion` column)

**Flow:** `tables` reports the rowversion column as not verified. Send nothing; say
which columns block it.

### Example 7: nobody can add rows

**Prompt:** "Row access on Employees shows nobody for Insert even though adding
is on. Fix it."

**Flow:** this is the explicit repair request. `getdef`; `access` with
`{"sheet": "Employees"}` and no `rows`; it adds All users only to enabled
actions with no audience and leaves every other setting. Echo that All users
means everyone with access to the sheet, not row-level security; `check
--base`; one update; readback; `check`. `out: null` means nothing was missing:
send nothing.
