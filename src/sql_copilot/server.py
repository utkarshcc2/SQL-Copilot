"""FastAPI server for SQL Copilot."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from sql_copilot import __version__
from sql_copilot.cache_limiter import SlidingWindowRateLimiter, TTLQueryCache
from sql_copilot.db_manager import DBManager, detect_chart_spec
from sql_copilot.models import (
    ExecuteSQLRequest,
    ModeConfigRequest,
    QueryRequest,
    QueryResult,
    SchemaOverview,
    SessionStats,
)
from sql_copilot.nl_to_sql import _PROVIDER_DEFAULTS, LLMConfig, generate_and_execute
from sql_copilot.sql_guard import SQLValidationError


def _resolve_frontend_dir() -> Path:
    """Locate `frontend/` in editable local runs and non-editable Docker installs."""
    candidates = (
        Path(__file__).resolve().parents[2] / "frontend",
        Path.cwd() / "frontend",
        Path("/app/frontend"),
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = _resolve_frontend_dir()

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Clean up temporary session SQLite databases on shutdown."""
    try:
        yield
    finally:
        db_manager.cleanup()


app = FastAPI(
    title="SQL Copilot",
    version=__version__,
    description="Schema-aware Text-to-SQL & AI Data Analytics Copilot",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

db_manager = DBManager()
query_cache: TTLQueryCache[QueryResult] = TTLQueryCache(ttl_seconds=300.0, max_entries=256)
rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60.0)
session_modes: dict[str, LLMConfig] = {}


def _get_mode_config(session_id: str) -> LLMConfig:
    return session_modes.get(session_id, LLMConfig())


def _safe_mode_response(session_id: str, config: LLMConfig) -> dict[str, Any]:
    if config.mode == "offline":
        model = "rule-based-offline"
    else:
        _, model = config.resolved_endpoint()
    return {
        "session_id": session_id,
        "mode": config.mode,
        "model": model,
        "has_api_key": bool(config.api_key),
    }


def _check_rate_limit(session_id: str) -> int:
    allowed, remaining = rate_limiter.allow(session_id)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded (30 requests/minute). Please wait briefly and try again.",
        )
    return remaining


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe for Render, Docker, and CI checks."""
    return {"status": "ok", "version": __version__}


@app.post("/api/demo", response_model=SchemaOverview)
def load_demo(session_id: str = Query(default="default")) -> SchemaOverview:
    """Load the built-in 4-table E-Commerce demo SQLite database."""
    query_cache.invalidate_prefix(f"{session_id}::")
    return db_manager.load_demo(session_id)


@app.post("/api/ingest", response_model=SchemaOverview)
async def ingest_dataset(
    file: UploadFile = File(...),  # noqa: B008
    session_id: str = Form(default="default"),
) -> SchemaOverview:
    """Upload a CSV, Excel (.xlsx), or SQLite (.db) file into the session workspace."""
    content = await file.read()
    filename = file.filename or "dataset.csv"
    try:
        schema = db_manager.ingest_file(session_id, filename, content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to ingest dataset: {exc}") from exc
    query_cache.invalidate_prefix(f"{session_id}::")
    return schema


@app.get("/api/schema", response_model=SchemaOverview)
def get_schema(session_id: str = Query(default="default")) -> SchemaOverview:
    """Return profiled schema DDL, row counts, PK/FK metadata, and sample values."""
    return db_manager.get_schema(session_id)


@app.post("/api/query", response_model=QueryResult)
def run_nl_query(body: QueryRequest) -> QueryResult:
    """Translate a natural-language question to read-only SQL and execute it."""
    _check_rate_limit(body.session_id)
    config = _get_mode_config(body.session_id)
    model_key = "offline" if config.mode == "offline" else config.resolved_endpoint()[1]
    cache_key = f"{body.session_id}::{config.mode}::{model_key}::{body.question.strip().lower()}"

    cached = query_cache.get(cache_key)
    if cached is not None:
        return cached.model_copy(update={"cache_hit": True, "execution_ms": 0.1})

    try:
        result = generate_and_execute(
            question=body.question,
            session_id=body.session_id,
            db_manager=db_manager,
            config=config,
        )
    except SQLValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=400, detail=f"SQL execution error: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        detail = f"LLM provider returned HTTP {exc.response.status_code}."
        raise HTTPException(status_code=502, detail=detail) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not reach LLM provider endpoint: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Query failed: {exc}") from exc

    query_cache.set(cache_key, result)
    return result


@app.post("/api/execute", response_model=QueryResult)
def execute_sql(body: ExecuteSQLRequest) -> QueryResult:
    """Execute user-edited SQL strictly through the read-only SQL guard."""
    _check_rate_limit(body.session_id)
    try:
        safe_sql, columns, rows, truncated, elapsed_ms = db_manager.execute_readonly(
            session_id=body.session_id,
            sql=body.sql,
        )
    except SQLValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=400, detail=f"SQL execution error: {exc}") from exc

    return QueryResult(
        question=None,
        sql=safe_sql,
        explanation="Executed directly via Read-Only SQL Editor.",
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
        execution_ms=elapsed_ms,
        cache_hit=False,
        mode_used="direct-sql",
        repaired=False,
        chart=detect_chart_spec(columns, rows, question=None),
    )


@app.get("/api/mode")
def get_mode(session_id: str = Query(default="default")) -> dict[str, Any]:
    """Return active NL-to-SQL mode without exposing API keys."""
    return _safe_mode_response(session_id, _get_mode_config(session_id))


@app.post("/api/mode")
def set_mode(
    body: ModeConfigRequest,
    session_id: str = Query(default="default"),
) -> dict[str, Any]:
    """Switch between Offline mode and optional online LLM providers."""
    if body.mode != "offline" and body.mode != "ollama" and not body.api_key.strip():
        env_key_map = {
            "gemini": "GEMINI_API_KEY",
            "groq": "GROQ_API_KEY",
            "openai": "OPENAI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
        }
        env_var = env_key_map.get(body.mode, "")
        env_val = os.getenv(env_var, "").strip()
        if not env_val:
            raise HTTPException(
                status_code=400,
                detail=f"An API key is required for '{body.mode}' mode (or set {env_var}).",
            )
        api_key = env_val
    else:
        api_key = body.api_key.strip()

    if body.mode != "offline" and body.mode not in _PROVIDER_DEFAULTS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider '{body.mode}'.")

    config = LLMConfig(
        mode=body.mode,
        api_key=api_key,
        model=body.model.strip(),
        base_url=body.base_url.strip(),
    )
    session_modes[session_id] = config
    query_cache.invalidate_prefix(f"{session_id}::")
    return _safe_mode_response(session_id, config)


@app.post("/api/reset", response_model=SchemaOverview)
def reset_session(session_id: str = Query(default="default")) -> SchemaOverview:
    """Reset the session to the Demo DB and clear cached queries and mode settings."""
    session_modes.pop(session_id, None)
    query_cache.invalidate_prefix(f"{session_id}::")
    return db_manager.reset_session(session_id)


@app.get("/api/stats", response_model=SessionStats)
def get_stats(session_id: str = Query(default="default")) -> SessionStats:
    """Return lightweight session telemetry for the dashboard."""
    schema = db_manager.get_schema(session_id)
    config = _get_mode_config(session_id)
    model = "rule-based-offline" if config.mode == "offline" else config.resolved_endpoint()[1]
    return SessionStats(
        session_id=session_id,
        source_name=schema.source_name,
        table_count=len(schema.tables),
        total_rows=sum(t.row_count for t in schema.tables),
        cache_hits=query_cache.hits,
        cache_misses=query_cache.misses,
        rate_limit_remaining=rate_limiter.remaining(session_id),
        mode=config.mode,
        model=model,
    )


if FRONTEND_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    """Serve the SQL Copilot single-page frontend."""
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend assets not found.")
    return FileResponse(str(index_path))


def main() -> None:
    """Run SQL Copilot with Uvicorn."""
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("sql_copilot.server:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
