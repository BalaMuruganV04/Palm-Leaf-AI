"""FastAPI backend wrapping db.py and assistant.py for the React UI."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from assistant import ask_sql_assistant
from db import get_schema_summary, load_config

MODELS = [
    "gemini-2.5-flash",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
]

app = FastAPI(title="Data Agent API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    question: str
    model: str = MODELS[0]
    history: list[dict[str, Any]] = []


@lru_cache(maxsize=1)
def _cached_schema() -> str:
    return get_schema_summary()


def _serialize_value(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, bytes):
        return val.hex()
    try:
        # Handle pandas NA / NaN
        if val != val:
            return None
    except Exception:
        pass
    return val


@app.get("/api/info")
def get_info() -> dict[str, Any]:
    cfg = load_config()
    return {
        "server": cfg.server,
        "database": cfg.database,
        "user": cfg.user,
        "models": MODELS,
    }


@app.post("/api/ask")
def ask_endpoint(req: AskRequest) -> dict[str, Any]:
    schema = _cached_schema()
    res = ask_sql_assistant(
        question=req.question,
        schema=schema,
        history=req.history,
        model=req.model,
    )

    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    if res.df is not None and not res.df.empty:
        columns = [str(c) for c in res.df.columns]
        for record in res.df.to_dict(orient="records"):
            rows.append({str(k): _serialize_value(v) for k, v in record.items()})

    return {
        "answer": res.answer,
        "sql": res.sql,
        "columns": columns,
        "rows": rows,
        "truncated": res.truncated,
        "error": res.error,
    }


DIST_DIR = Path(__file__).resolve().parent / "frontend" / "dist"
if DIST_DIR.exists():
    assets_dir = DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        target = DIST_DIR / full_path
        if full_path and target.is_file():
            return FileResponse(target)
        return FileResponse(DIST_DIR / "index.html")
