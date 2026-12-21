"""Gemini-powered T-SQL assistant for AdventureWorks2025."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from dotenv import find_dotenv, load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from db import run_read_only_query


class SQLPlan(BaseModel):
    can_answer: bool = Field(
        description="True if the question can be answered with a read-only T-SQL SELECT/WITH query against AdventureWorks2025."
    )
    sql: str = Field(
        default="",
        description="Valid Microsoft SQL Server T-SQL SELECT or WITH query using schema-qualified table names (e.g. Sales.SalesOrderHeader). Empty if can_answer is False.",
    )
    explanation: str = Field(
        description="Brief explanation of the query logic, or why the question cannot be answered."
    )


@dataclass
class AssistantResult:
    answer: str
    sql: str
    df: pd.DataFrame | None = None
    truncated: bool = False
    error: str | None = None


def _get_client() -> genai.Client:
    env_path = find_dotenv(usecwd=True) or str(Path(__file__).resolve().parent / ".env")
    load_dotenv(env_path, override=True)
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set in .env or environment variables.")
    return genai.Client(api_key=api_key)


def _format_history(history: list[dict] | None, max_turns: int = 6) -> str:
    if not history:
        return "None"
    recent = history[-max_turns:]
    lines: list[str] = []
    for msg in recent:
        role = msg.get("role", "user").upper()
        content = msg.get("content", "")
        sql = msg.get("sql", "")
        entry = f"{role}: {content}"
        if sql:
            entry += f"\n  [SQL used: {sql}]"
        lines.append(entry)
    return "\n".join(lines)


def _generate_sql_plan(
    client: genai.Client,
    model: str,
    question: str,
    schema: str,
    history: list[dict] | None,
    previous_error: str | None = None,
    previous_sql: str | None = None,
) -> SQLPlan:
    system_instruction = (
        "You are an expert Microsoft SQL Server (T-SQL) data analyst for the AdventureWorks2025 database.\n"
        "Rules:\n"
        "1. Generate ONLY a single read-only SELECT or WITH (CTE) query. Never generate INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, EXEC, or multi-statement queries.\n"
        "2. Always use schema-qualified table names (e.g. Sales.SalesOrderHeader, Production.Product).\n"
        "3. Use T-SQL syntax (e.g. TOP N instead of LIMIT, DATEPART/YEAR/MONTH, STRING_AGG).\n"
        "4. Use aliases for readability and limit large unaggregated listings with TOP 100 unless the user asks for a specific count.\n"
        "5. If the user asks for something impossible or outside the schema, set can_answer=False and explain why.\n"
    )

    prompt_parts = [
        f"## Database Schema\n{schema}",
        f"## Recent Conversation\n{_format_history(history)}",
        f"## User Question\n{question}",
    ]
    if previous_error:
        prompt_parts.append(
            f"## Previous Attempt Failed\nSQL:\n{previous_sql}\nError:\n{previous_error}\nPlease fix the T-SQL query."
        )

    response = client.models.generate_content(
        model=model,
        contents="\n\n".join(prompt_parts),
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=SQLPlan,
            temperature=0.1,
        ),
    )
    return SQLPlan.model_validate_json(response.text)


def _summarize_results(
    client: genai.Client,
    model: str,
    question: str,
    sql: str,
    df: pd.DataFrame,
    truncated: bool,
) -> str:
    if df.empty:
        return "The query ran successfully, but returned **0 rows**."

    preview = df.head(20).to_csv(index=False)
    trunc_note = " (results truncated to first 500 rows)" if truncated else ""
    prompt = (
        f"User question: {question}\n\n"
        f"SQL executed:\n```sql\n{sql}\n```\n\n"
        f"Returned {len(df)} row(s){trunc_note}. Top rows:\n{preview}\n\n"
        "Provide a clear, concise answer in plain English directly addressing the user's question based on these results."
    )
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.2),
    )
    return response.text.strip()


def ask_sql_assistant(
    question: str,
    schema: str,
    history: list[dict] | None = None,
    model: str = "gemini-3.8-flash",
) -> AssistantResult:
    """Translate a natural-language question to T-SQL, run it read-only, and summarize."""
    client = _get_client()
    plan = _generate_sql_plan(client, model, question, schema, history)

    if not plan.can_answer or not plan.sql.strip():
        return AssistantResult(answer=plan.explanation, sql="")

    last_sql = plan.sql
    try:
        df, truncated = run_read_only_query(last_sql)
    except Exception as first_err:
        # One automatic self-correction attempt on SQL/validation errors
        retry_plan = _generate_sql_plan(
            client,
            model,
            question,
            schema,
            history,
            previous_error=str(first_err),
            previous_sql=last_sql,
        )
        if not retry_plan.can_answer or not retry_plan.sql.strip():
            return AssistantResult(
                answer=retry_plan.explanation,
                sql=last_sql,
                error=str(first_err),
            )
        last_sql = retry_plan.sql
        try:
            df, truncated = run_read_only_query(last_sql)
        except Exception as second_err:
            return AssistantResult(
                answer=f"Query failed: {second_err}",
                sql=last_sql,
                error=str(second_err),
            )

    summary = _summarize_results(client, model, question, last_sql, df, truncated)
    return AssistantResult(answer=summary, sql=last_sql, df=df, truncated=truncated)
