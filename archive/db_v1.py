"""Database connection, schema introspection, and read-only query execution."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pandas as pd
import pyodbc
from dotenv import find_dotenv, load_dotenv

DEFAULT_SERVER = "TRUCSPF59WR6F"
DEFAULT_DATABASE = "AdventureWorks2025"
DEFAULT_USERNAME = "ai_agent"
DEFAULT_DRIVER = "ODBC Driver 18 for SQL Server"

_FORBIDDEN_KEYWORDS = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|"
    r"EXEC|EXECUTE|GRANT|REVOKE|DENY|BACKUP|RESTORE|DBCC|"
    r"BULK|OPENROWSET|OPENDATASOURCE|INTO"
    r")\b",
    re.IGNORECASE,
)


def _load_env() -> None:
    env_path = find_dotenv(usecwd=True) or str(Path(__file__).resolve().parent / ".env")
    load_dotenv(env_path, override=True)


def get_connection() -> pyodbc.Connection:
    """Create a pyodbc connection to AdventureWorks2025 using .env credentials."""
    _load_env()
    server = os.getenv("DB_SERVER", DEFAULT_SERVER)
    database = os.getenv("DB_NAME", DEFAULT_DATABASE)
    username = os.getenv("DB_USER", DEFAULT_USERNAME)
    password = os.getenv("DB_PASSWORD")
    if not password:
        raise ValueError("DB_PASSWORD is not set in .env or environment variables.")

    escaped_pwd = "{" + password.replace("}", "}}") + "}"
    conn_str = (
        f"DRIVER={{{DEFAULT_DRIVER}}};"
        f"SERVER={server};"
        f"DATABASE={database};"
        f"UID={username};"
        f"PWD={escaped_pwd};"
        "Encrypt=yes;"
        "TrustServerCertificate=yes;"
    )
    return pyodbc.connect(conn_str, timeout=15)


def _strip_comments_and_literals(sql: str) -> str:
    """Remove SQL comments and string literals before keyword inspection."""
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"N?'(?:''|[^'])*'", " '' ", sql)
    return sql


def validate_read_only_sql(sql: str) -> str:
    """Ensure the SQL is a single read-only SELECT or WITH query."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("Generated SQL query is empty.")

    sanitized = _strip_comments_and_literals(cleaned).strip()
    if ";" in sanitized:
        raise ValueError("Multiple SQL statements are not allowed.")

    if not re.match(r"^(SELECT|WITH)\b", sanitized, re.IGNORECASE):
        raise ValueError("Only read-only SELECT / WITH queries are allowed.")

    match = _FORBIDDEN_KEYWORDS.search(sanitized)
    if match:
        raise ValueError(f"Disallowed SQL keyword detected: {match.group(1).upper()}")

    return cleaned


def run_read_only_query(sql: str, max_rows: int = 500) -> tuple[pd.DataFrame, bool]:
    """Validate and execute a read-only T-SQL query, returning (DataFrame, truncated)."""
    safe_sql = validate_read_only_sql(sql)
    with get_connection() as conn:
        conn.timeout = 30
        cursor = conn.cursor()
        cursor.execute(safe_sql)
        if cursor.description is None:
            return pd.DataFrame(), False
        columns = [col[0] for col in cursor.description]
        rows = cursor.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        if truncated:
            rows = rows[:max_rows]
        df = pd.DataFrame.from_records(rows, columns=columns)
        return df, truncated


def get_schema_summary() -> str:
    """Return a compact schema summary (tables, columns, types, and foreign keys)."""
    col_query = """
    SELECT
        TABLE_SCHEMA,
        TABLE_NAME,
        COLUMN_NAME,
        DATA_TYPE
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA NOT IN ('sys', 'INFORMATION_SCHEMA')
    ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION;
    """
    fk_query = """
    SELECT
        OBJECT_SCHEMA_NAME(fk.parent_object_id) + '.' + OBJECT_NAME(fk.parent_object_id) AS from_table,
        COL_NAME(fkc.parent_object_id, fkc.parent_column_id) AS from_col,
        OBJECT_SCHEMA_NAME(fk.referenced_object_id) + '.' + OBJECT_NAME(fk.referenced_object_id) AS to_table,
        COL_NAME(fkc.referenced_object_id, fkc.referenced_column_id) AS to_col
    FROM sys.foreign_keys fk
    JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    ORDER BY from_table, from_col;
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        col_rows = cursor.execute(col_query).fetchall()
        fk_rows = cursor.execute(fk_query).fetchall()

    tables: dict[str, list[str]] = {}
    for schema, table, col, dtype in col_rows:
        key = f"{schema}.{table}"
        tables.setdefault(key, []).append(f"{col} ({dtype})")

    lines = ["### Tables and Columns"]
    for table_name, cols in tables.items():
        lines.append(f"- {table_name}: " + ", ".join(cols))

    if fk_rows:
        lines.append("\n### Foreign Keys")
        for from_t, from_c, to_t, to_c in fk_rows:
            lines.append(f"- {from_t}.{from_c} -> {to_t}.{to_c}")

    return "\n".join(lines)
