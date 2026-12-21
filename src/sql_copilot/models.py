"""Pydantic models for SQL Copilot API requests, responses, and schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ColumnInfo(BaseModel):
    """Metadata for a single database column."""

    name: str
    data_type: str
    nullable: bool = True
    primary_key: bool = False
    foreign_key: str | None = None
    sample_values: list[str] = Field(default_factory=list)
    distinct_count: int | None = None
    null_count: int | None = None
    min_value: str | None = None
    max_value: str | None = None
    avg_value: float | None = None
    top_values: list[tuple[str, int]] = Field(default_factory=list)


class TableSchema(BaseModel):
    """Schema and profiling summary for a single SQLite table."""

    name: str
    row_count: int
    ddl: str
    columns: list[ColumnInfo] = Field(default_factory=list)


class SchemaOverview(BaseModel):
    """Complete database schema overview for a session."""

    session_id: str
    source_name: str
    tables: list[TableSchema] = Field(default_factory=list)


class ChartSpec(BaseModel):
    """Auto-detected chart configuration for query results."""

    chart_type: Literal["bar", "line", "pie"]
    label_column: str
    value_columns: list[str]
    title: str


class QueryResult(BaseModel):
    """Execution result for a natural-language or direct SQL query."""

    question: str | None = None
    sql: str
    explanation: str = ""
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    execution_ms: float = 0.0
    cache_hit: bool = False
    mode_used: str = "offline"
    repaired: bool = False
    chart: ChartSpec | None = None


class QueryRequest(BaseModel):
    """Request body for natural-language to SQL querying."""

    session_id: str = "default"
    question: str = Field(..., min_length=2, max_length=1000)


class ExecuteSQLRequest(BaseModel):
    """Request body for running user-edited read-only SQL directly."""

    session_id: str = "default"
    sql: str = Field(..., min_length=3, max_length=5000)


class ModeConfigRequest(BaseModel):
    """Request body for configuring Offline vs Online LLM mode."""

    mode: Literal["offline", "gemini", "groq", "openai", "openrouter", "ollama"] = "offline"
    api_key: str = ""
    model: str = ""
    base_url: str = ""


class SessionStats(BaseModel):
    """Operational telemetry for the active session."""

    session_id: str
    source_name: str
    table_count: int
    total_rows: int
    cache_hits: int
    cache_misses: int
    rate_limit_remaining: int
    mode: str
    model: str
