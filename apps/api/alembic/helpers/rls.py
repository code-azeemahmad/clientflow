"""Row-level security for tenant tables (docs/database.md §4).

`enable_rls(table)` enables and forces RLS and adds the `tenant_isolation` policy, which
matches rows of the firm in the transaction-local setting `app.current_firm` (set by
`app.core.db.tenant_session`). An unset or empty setting matches nothing (fails closed):
`NULLIF(..., '')` avoids the cast error Postgres raises for `''::uuid` once the setting has
been used on a pooled connection.
"""

from alembic import op
from helpers.identifiers import checked_identifier

POLICY_NAME = "tenant_isolation"


def _tenant_condition(column: str) -> str:
    return f"{column} = NULLIF(current_setting('app.current_firm', true), '')::uuid"


def enable_rls_sql(table: str, column: str = "firm_id") -> list[str]:
    table = checked_identifier(table)
    condition = _tenant_condition(checked_identifier(column))
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"CREATE POLICY {POLICY_NAME} ON {table} USING ({condition}) WITH CHECK ({condition})",
    ]


def disable_rls_sql(table: str) -> list[str]:
    table = checked_identifier(table)
    return [
        f"DROP POLICY {POLICY_NAME} ON {table}",
        f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
    ]


def enable_rls(table: str, column: str = "firm_id") -> None:
    """Use in upgrade(). For `firms` itself pass `column="id"`."""
    for statement in enable_rls_sql(table, column):
        op.execute(statement)


def disable_rls(table: str) -> None:
    """Use in downgrade(), before dropping the table's columns or the table."""
    for statement in disable_rls_sql(table):
        op.execute(statement)
