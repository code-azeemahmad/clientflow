"""SECURITY DEFINER pre-tenant functions (docs/database.md §4, decision D-27).

A definer function runs as its owner. Tenant tables FORCE RLS, so the functions are owned
by `clientflow_definer` (NOLOGIN, BYPASSRLS) instead of `clientflow_owner`, which would see
no rows. Migrations (as clientflow_owner, a SET-only member of the definer role) create and
drop them under `SET LOCAL ROLE clientflow_definer`, so the definer owns them from the start.
The definer holds CREATE on schema public only inside that step (granted and revoked in the
same migration transaction), so code running as the definer can never plant new objects.
Each function:

- pins `search_path` (pg_temp last) so objects in other schemas cannot shadow its tables;
- returns ids only;
- is executable by `clientflow_app` only (EXECUTE revoked from PUBLIC).

The definer role reads only tables granted with `grant_definer_select`.
"""

import re
from dataclasses import dataclass
from typing import Literal

from alembic import op
from helpers.identifiers import checked_identifier

DEFINER_ROLE = "clientflow_definer"
APP_ROLE = "clientflow_app"
SEARCH_PATH = "pg_catalog, public, pg_temp"
_BODY_QUOTE = "$fn$"
# The argument list is reused verbatim in GRANT/DROP, which reject defaults and need IN args.
_UNSUPPORTED_ARGUMENT = re.compile(r"\b(DEFAULT|OUT|INOUT|VARIADIC)\b|=", re.IGNORECASE)


@dataclass(frozen=True)
class DefinerFunction:
    """A pre-tenant lookup. `arguments` and `returns` are SQL, e.g. `"p_hash bytea"` and
    `"TABLE (session_id uuid, firm_id uuid)"`; `body` is the function body.

    These strings are spliced into DDL unchecked: they come from migration authors only and
    must never carry user input. Arguments are plain IN parameters without defaults.
    """

    name: str
    arguments: str
    returns: str
    body: str
    language: Literal["sql", "plpgsql"] = "sql"
    volatility: Literal["STABLE", "VOLATILE"] = "STABLE"

    def __post_init__(self) -> None:
        checked_identifier(self.name)
        if _BODY_QUOTE in self.body:
            raise ValueError(f"function body must not contain {_BODY_QUOTE}")
        if _UNSUPPORTED_ARGUMENT.search(self.arguments):
            raise ValueError("arguments must be plain IN parameters without defaults")

    @property
    def signature(self) -> str:
        return f"{self.name}({self.arguments})"


def create_definer_function_sql(function: DefinerFunction) -> list[str]:
    signature = function.signature
    return [
        f"GRANT CREATE ON SCHEMA public TO {DEFINER_ROLE}",
        f"SET LOCAL ROLE {DEFINER_ROLE}",
        f"CREATE FUNCTION {signature} RETURNS {function.returns}"
        f" LANGUAGE {function.language} {function.volatility} SECURITY DEFINER"
        f" SET search_path = {SEARCH_PATH}"
        f" AS {_BODY_QUOTE}{function.body}{_BODY_QUOTE}",
        f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC",
        f"GRANT EXECUTE ON FUNCTION {signature} TO {APP_ROLE}",
        "RESET ROLE",
        f"REVOKE CREATE ON SCHEMA public FROM {DEFINER_ROLE}",
    ]


def drop_definer_function_sql(function: DefinerFunction) -> list[str]:
    return [f"SET LOCAL ROLE {DEFINER_ROLE}", f"DROP FUNCTION {function.signature}", "RESET ROLE"]


def grant_definer_select_sql(*tables: str) -> list[str]:
    names = ", ".join(checked_identifier(table) for table in tables)
    return [f"GRANT SELECT ON {names} TO {DEFINER_ROLE}"]


def revoke_definer_select_sql(*tables: str) -> list[str]:
    names = ", ".join(checked_identifier(table) for table in tables)
    return [f"REVOKE SELECT ON {names} FROM {DEFINER_ROLE}"]  # noqa: S608  # identifiers checked


def _execute(statements: list[str]) -> None:
    for statement in statements:
        op.execute(statement)


def create_definer_function(function: DefinerFunction) -> None:
    _execute(create_definer_function_sql(function))


def drop_definer_function(function: DefinerFunction) -> None:
    _execute(drop_definer_function_sql(function))


def grant_definer_select(*tables: str) -> None:
    """Run before creating the functions that read `tables` (the definer has no other access)."""
    _execute(grant_definer_select_sql(*tables))


def revoke_definer_select(*tables: str) -> None:
    """Run in downgrade() after dropping the functions that read `tables`."""
    _execute(revoke_definer_select_sql(*tables))
