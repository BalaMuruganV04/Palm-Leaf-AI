"""Database connection, SQL safety checks, query execution, and schema lookup.

This module is intentionally read-only. SQL is parsed and checked before it
is sent to SQL Server, so the assistant cannot change the database.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd
import pyodbc
import sqlglot
from dotenv import find_dotenv, load_dotenv
from sqlglot import exp
from sqlglot.errors import SqlglotError


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_DATABASE = "AdventureWorks2025"
DEFAULT_USERNAME = "ai_agent"
DEFAULT_DRIVER = "ODBC Driver 18 for SQL Server"


@dataclass(frozen=True)
class DBConfig:
    """The settings needed to connect to SQL Server."""

    server: str
    database: str
    user: str
    password: str
    driver: str = DEFAULT_DRIVER
    trust_server_certificate: bool = False
    login_timeout: int = 15
    query_timeout: int = 30


def _load_environment_file() -> None:
    """Load the project's .env file, if one exists."""

    env_path = find_dotenv(usecwd=True)
    if not env_path:
        env_path = str(Path(__file__).resolve().parent / ".env")

    # Real environment variables still take priority because override=False.
    load_dotenv(env_path)


def _read_bool_environment_variable(name: str, default: str = "no") -> bool:
    """Read an environment variable as a true/false value."""

    value = os.getenv(name, default).lower()
    return value in {"1", "true", "yes"}


@lru_cache(maxsize=1)
def load_config() -> DBConfig:
    """Read database settings from .env/environment variables once."""

    _load_environment_file()

    server = os.getenv("DB_SERVER")
    password = os.getenv("DB_PASSWORD")

    if not server:
        raise ValueError("DB_SERVER is not set in .env or environment variables.")
    if not password:
        raise ValueError("DB_PASSWORD is not set in .env or environment variables.")

    return DBConfig(
        server=server,
        database=os.getenv("DB_NAME", DEFAULT_DATABASE),
        user=os.getenv("DB_USER", DEFAULT_USERNAME),
        password=password,
        driver=os.getenv("DB_DRIVER", DEFAULT_DRIVER),
        trust_server_certificate=_read_bool_environment_variable("DB_TRUST_CERT"),
        login_timeout=int(os.getenv("DB_LOGIN_TIMEOUT", "15")),
        query_timeout=int(os.getenv("DB_QUERY_TIMEOUT", "30")),
    )


def _escape_sql_server_password(password: str) -> str:
    """Escape a password for a SQL Server ODBC connection string."""

    # Braces protect special characters. A closing brace inside the password
    # must itself be doubled.
    return "{" + password.replace("}", "}}") + "}"


def get_connection() -> pyodbc.Connection:
    """Open and return a SQL Server connection.

    Callers should close the returned connection. The query functions below
    use context managers so that this always happens, even after an error.
    """

    config = load_config()
    escaped_password = _escape_sql_server_password(config.password)
    trust_certificate = "yes" if config.trust_server_certificate else "no"

    connection_string = (
        f"DRIVER={{{config.driver}}};"
        f"SERVER={config.server};"
        f"DATABASE={config.database};"
        f"UID={config.user};"
        f"PWD={escaped_password};"
        "Encrypt=yes;"
        f"TrustServerCertificate={trust_certificate};"
    )

    return pyodbc.connect(connection_string, timeout=config.login_timeout)


# ---------------------------------------------------------------------------
# SQL validation
# ---------------------------------------------------------------------------


class UnsafeSQLError(ValueError):
    """Raised when SQL is not a safe, read-only query."""


class QueryExecutionError(RuntimeError):
    """Raised when SQL Server cannot run an already validated query."""

    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


BLOCKED_TABLES = ("person.password",)
BLOCKED_FUNCTIONS = ("OPENROWSET", "OPENQUERY", "OPENDATASOURCE", "OPENXML")
BLOCKED_FUNCTION_PREFIXES = ("XP_", "SP_")
DIALECT = "tsql"


# A valid query must start with SELECT, or be a set operation such as UNION.
# A query beginning with WITH is represented by SQLGlot as a Select.
ALLOWED_QUERY_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)


def _existing_sqlglot_nodes(*names: str) -> tuple[type, ...]:
    """Return SQLGlot node classes that exist in the installed version."""

    return tuple(getattr(exp, name) for name in names if hasattr(exp, name))


# These nodes represent statements or clauses that can write data, change the
# database, or execute server commands.
FORBIDDEN_SQL_NODES = _existing_sqlglot_nodes(
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "TruncateTable",
    "Into",  # SELECT ... INTO
    "Command",  # EXEC, WAITFOR, DBCC, BACKUP, and similar statements
    "Set",
    "Use",
    "Declare",
    "Kill",
    "Grant",
    "Transaction",
    "Commit",
    "Rollback",
)


def _parse_read_only_sql(sql: str) -> exp.Expression:
    """Parse SQL and return its syntax tree if it passes safety checks."""

    cleaned_sql = sql.strip().rstrip(";").strip()
    if not cleaned_sql:
        raise UnsafeSQLError("Generated SQL query is empty.")

    try:
        statements = [
            statement
            for statement in sqlglot.parse(cleaned_sql, read=DIALECT)
            if statement is not None
        ]
    except SqlglotError as exc:
        raise UnsafeSQLError(f"SQL could not be parsed: {exc}") from exc

    if len(statements) != 1:
        raise UnsafeSQLError("Exactly one SQL statement is allowed.")

    query_tree = statements[0]
    if not isinstance(query_tree, ALLOWED_QUERY_ROOTS):
        raise UnsafeSQLError("Only read-only SELECT / WITH queries are allowed.")

    for node in query_tree.find_all(exp.Expression):
        if isinstance(node, FORBIDDEN_SQL_NODES):
            operation = type(node).__name__.upper()
            raise UnsafeSQLError(f"Disallowed SQL operation detected: {operation}")

        if isinstance(node, exp.Table):
            if node.catalog:
                raise UnsafeSQLError(
                    "Cross-database or linked-server references are not allowed."
                )

            full_table_name = f"{node.db}.{node.name}".lower()
            if full_table_name in BLOCKED_TABLES:
                raise UnsafeSQLError(
                    f"Access to table {full_table_name} is not allowed."
                )

        elif isinstance(node, exp.Anonymous):
            function_name = str(node.name).upper()
            is_blocked_name = function_name in BLOCKED_FUNCTIONS
            starts_with_blocked_prefix = function_name.startswith(
                BLOCKED_FUNCTION_PREFIXES
            )

            if is_blocked_name or starts_with_blocked_prefix:
                raise UnsafeSQLError(
                    f"Disallowed function detected: {function_name}"
                )

    return query_tree


def _add_row_cap(query_tree: exp.Expression, max_rows: int) -> exp.Expression:
    """Add TOP max_rows to a simple SELECT with no existing limit."""

    is_simple_select = isinstance(query_tree, exp.Select)
    has_limit = query_tree.args.get("limit")
    has_offset = query_tree.args.get("offset")
    has_fetch = query_tree.args.get("fetch")

    if is_simple_select and not has_limit and not has_offset and not has_fetch:
        return query_tree.limit(max_rows)

    return query_tree


def validate_read_only_sql(sql: str) -> str:
    """Validate SQL and return the exact SQL text that was inspected."""

    query_tree = _parse_read_only_sql(sql)
    return query_tree.sql(dialect=DIALECT)


# ---------------------------------------------------------------------------
# Query execution
# ---------------------------------------------------------------------------


def run_read_only_query(
    sql: str,
    max_rows: int = 500,
) -> tuple[pd.DataFrame, bool]:
    """Validate and execute SQL, returning ``(dataframe, was_truncated)``."""

    try:
        query_tree = _parse_read_only_sql(sql)
    except UnsafeSQLError as exc:
        logger.warning("Rejected SQL (%s): %s", exc, sql)
        raise

    # Fetch one extra row. That lets us tell the caller whether the result was
    # shortened to max_rows.
    safe_sql = _add_row_cap(query_tree, max_rows + 1).sql(dialect=DIALECT)
    start_time = time.perf_counter()

    try:
        with closing(get_connection()) as connection:
            connection.timeout = load_config().query_timeout

            with closing(connection.cursor()) as cursor:
                cursor.execute(safe_sql)

                # A SELECT has a description. This guard makes the function
                # safe if a database driver ever returns no result set.
                if cursor.description is None:
                    return pd.DataFrame(), False

                column_names = [column[0] for column in cursor.description]
                rows = cursor.fetchmany(max_rows + 1)

    except pyodbc.Error as exc:
        logger.error("Query failed: %s | SQL: %s", exc, safe_sql)

        sql_state = str(exc.args[0]) if exc.args else ""
        retryable = sql_state.startswith("42")
        raise QueryExecutionError(str(exc), retryable=retryable) from exc

    was_truncated = len(rows) > max_rows
    if was_truncated:
        rows = rows[:max_rows]

    dataframe = pd.DataFrame.from_records(rows, columns=column_names)
    elapsed_ms = (time.perf_counter() - start_time) * 1000
    logger.info(
        "Query OK: %d rows%s in %.0f ms",
        len(dataframe),
        " (truncated)" if was_truncated else "",
        elapsed_ms,
    )

    dataframe.attrs["executed_sql"] = safe_sql
    return dataframe, was_truncated


# ---------------------------------------------------------------------------
# Schema introspection
# ---------------------------------------------------------------------------


COLUMNS_SQL = """
SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA NOT IN ('sys', 'INFORMATION_SCHEMA')
ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION;
"""

PRIMARY_KEYS_SQL = """
SELECT kcu.TABLE_SCHEMA, kcu.TABLE_NAME, kcu.COLUMN_NAME
FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
  ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
 AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
ORDER BY kcu.TABLE_SCHEMA, kcu.TABLE_NAME, kcu.ORDINAL_POSITION;
"""

FOREIGN_KEYS_SQL = """
SELECT
    OBJECT_SCHEMA_NAME(fk.parent_object_id) + '.' + OBJECT_NAME(fk.parent_object_id) AS from_table,
    COL_NAME(fkc.parent_object_id, fkc.parent_column_id) AS from_col,
    OBJECT_SCHEMA_NAME(fk.referenced_object_id) + '.' + OBJECT_NAME(fk.referenced_object_id) AS to_table,
    COL_NAME(fkc.referenced_object_id, fkc.referenced_column_id) AS to_col
FROM sys.foreign_keys fk
JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
ORDER BY from_table, from_col;
"""


def _is_blocked_table(table_name: str) -> bool:
    """Return True when a table should be hidden from the assistant."""

    return table_name.lower() in BLOCKED_TABLES


@lru_cache(maxsize=1)
def get_schema_summary() -> str:
    """Return a compact summary of visible tables, keys, and relationships.

    The summary is cached for the life of the process. If the database schema
    changes, call ``get_schema_summary.cache_clear()`` before requesting it
    again.
    """

    with closing(get_connection()) as connection:
        with closing(connection.cursor()) as cursor:
            column_rows = cursor.execute(COLUMNS_SQL).fetchall()
            primary_key_rows = cursor.execute(PRIMARY_KEYS_SQL).fetchall()
            foreign_key_rows = cursor.execute(FOREIGN_KEYS_SQL).fetchall()

    # Build a mapping such as:
    # {"Sales.Customer": ["CustomerID (int)", "PersonID (int)"]}
    tables: dict[str, list[str]] = {}
    for schema_name, table_name, column_name, data_type in column_rows:
        full_table_name = f"{schema_name}.{table_name}"
        if _is_blocked_table(full_table_name):
            continue

        tables.setdefault(full_table_name, []).append(
            f"{column_name} ({data_type})"
        )

    primary_keys: dict[str, list[str]] = {}
    for schema_name, table_name, column_name in primary_key_rows:
        full_table_name = f"{schema_name}.{table_name}"
        if full_table_name in tables:
            primary_keys.setdefault(full_table_name, []).append(column_name)

    lines = ["### Tables and Columns"]
    for table_name, columns in tables.items():
        key_columns = primary_keys.get(table_name)
        primary_key_text = ""
        if key_columns:
            primary_key_text = f" [PK: {', '.join(key_columns)}]"

        column_text = ", ".join(columns)
        lines.append(f"- {table_name}{primary_key_text}: {column_text}")

    visible_foreign_keys = [
        (from_table, from_column, to_table, to_column)
        for from_table, from_column, to_table, to_column in foreign_key_rows
        if not _is_blocked_table(from_table)
        and not _is_blocked_table(to_table)
    ]

    if visible_foreign_keys:
        lines.append("\n### Foreign Keys")
        for from_table, from_column, to_table, to_column in visible_foreign_keys:
            lines.append(
                f"- {from_table}.{from_column} -> {to_table}.{to_column}"
            )

    return "\n".join(lines)
