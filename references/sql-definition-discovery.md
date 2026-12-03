# Discover physical SQL schema without a separate SQL sign-in

When a user supplies a Fabric SQL database for PowerTable maintenance, try the
authorized SQL database definition API before requesting an Azure SQL token.
That read is the public
`POST /workspaces/{workspace}/sqlDatabases/{database}/getDefinition?format=sqlproj`
operation, a long-running operation whose result carries the SQL project parts.
The bundled client is allowed to call it, but no command runs it yet: it ships
only as a library function, and the capability gaps ledger records that. Say so,
and ask for the table's `CREATE TABLE` script from the SQL project instead of
writing code against the runtime. This is read-only metadata; never deploy the
returned DDL.

The current target's exported `CREATE TABLE` scripts proved its physical columns,
primary keys, identity flags, types, nullability, unique and foreign-key constraints.
`python scripts/plan.py construct-native sql-table --input sql-table.request.json --out table.json`
parses the captured ordinary column syntax conservatively. The request is
`{"sql": <the CREATE TABLE script>, "schema": <schema name>, "table": <table name>}`.
Inspect the original constraints too; do not infer unknown columns or identities
from semantic-model labels. Use this metadata with `construct-native table-column` and
`powertable-table`, then verify native PowerTable table/schema in its actual
visual/source context. Metadata export does not prove SQL credential delegation,
rendering, lookups or row-save access.

The API requires database read/write permissions even though this operation
exports metadata. On a denied/unsupported result, retain the exact failure and
continue independent work; do not invent a schema or create another connection.
Source: [Microsoft SQL database definition API](https://learn.microsoft.com/en-us/rest/api/fabric/sqldatabase/items/get-sql-database-definition)
and [SQL project definition format](https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/definitions/sql-database-definition).
