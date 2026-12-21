"""Offline schema-aware NL-to-SQL engine and optional online LLM SQL agent."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any

import httpx

from sql_copilot.db_manager import DBManager, detect_chart_spec
from sql_copilot.models import QueryResult, SchemaOverview, TableSchema
from sql_copilot.sql_guard import SQLValidationError

_PROVIDER_DEFAULTS: dict[str, tuple[str, str]] = {
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "gemini-2.0-flash",
    ),
    "groq": (
        "https://api.groq.com/openai/v1/chat/completions",
        "llama-3.3-70b-versatile",
    ),
    "openai": (
        "https://api.openai.com/v1/chat/completions",
        "gpt-4o-mini",
    ),
    "openrouter": (
        "https://openrouter.ai/api/v1/chat/completions",
        "google/gemini-2.0-flash-001",
    ),
    "ollama": (
        "http://localhost:11434/v1/chat/completions",
        "llama3.2",
    ),
}

_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "for",
        "to",
        "by",
        "and",
        "or",
        "is",
        "are",
        "show",
        "me",
        "give",
        "get",
        "list",
        "what",
        "which",
        "how",
        "many",
        "all",
        "find",
        "with",
        "from",
        "my",
        "our",
    }
)


@dataclass
class LLMConfig:
    """Active NL-to-SQL engine configuration for a session."""

    mode: str = "offline"
    api_key: str = ""
    model: str = ""
    base_url: str = ""

    def resolved_endpoint(self) -> tuple[str, str]:
        """Return `(chat_completions_url, model_name)` for the active online provider."""
        default_url, default_model = _PROVIDER_DEFAULTS[self.mode]
        raw_url = self.base_url.strip().rstrip("/")
        if raw_url:
            if not raw_url.endswith("/chat/completions"):
                if raw_url.endswith("/v1"):
                    raw_url = f"{raw_url}/chat/completions"
                else:
                    raw_url = f"{raw_url}/v1/chat/completions"
            url = raw_url
        else:
            url = default_url
        model = self.model.strip() or default_model
        return url, model


def _extract_limit(question: str, default: int = 10) -> int:
    match = re.search(r"\b(?:top|first|last|limit)\s+(\d{1,3})\b", question, re.IGNORECASE)
    if match:
        return max(1, min(100, int(match.group(1))))
    return default


def _quote_ident(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _generate_ecommerce_offline_sql(question: str) -> tuple[str, str] | None:
    """Handle rich analytical queries for the built-in E-Commerce demo schema."""
    q = question.lower().strip()
    limit = _extract_limit(q, default=10)

    if any(k in q for k in ("month", "monthly", "trend", "over time", "timeline")):
        return (
            "SELECT substr(order_date, 1, 7) AS month,\n"
            "       ROUND(SUM(total_amount), 2) AS total_revenue,\n"
            "       COUNT(order_id) AS order_count\n"
            "FROM orders\n"
            "WHERE status != 'Cancelled'\n"
            "GROUP BY month\n"
            "ORDER BY month ASC",
            "Aggregates non-cancelled order revenue and order volume by month.",
        )

    if "category" in q:
        return (
            "SELECT p.category,\n"
            "       ROUND(SUM(oi.line_total), 2) AS revenue,\n"
            "       SUM(oi.quantity) AS units_sold\n"
            "FROM order_items oi\n"
            "JOIN products p ON p.product_id = oi.product_id\n"
            "JOIN orders o ON o.order_id = oi.order_id\n"
            "WHERE o.status != 'Cancelled'\n"
            "GROUP BY p.category\n"
            "ORDER BY revenue DESC",
            "Breaks down revenue and units sold across product categories (excluding cancelled).",
        )

    if any(k in q for k in ("city", "cities", "location", "region")):
        return (
            "SELECT c.city,\n"
            "       ROUND(SUM(o.total_amount), 2) AS revenue,\n"
            "       COUNT(DISTINCT o.order_id) AS orders\n"
            "FROM orders o\n"
            "JOIN customers c ON c.customer_id = o.customer_id\n"
            "WHERE o.status != 'Cancelled'\n"
            "GROUP BY c.city\n"
            "ORDER BY revenue DESC",
            "Calculates non-cancelled revenue and order counts by customer city.",
        )

    if any(k in q for k in ("segment", "tier")):
        return (
            "SELECT c.segment,\n"
            "       COUNT(DISTINCT c.customer_id) AS customers,\n"
            "       ROUND(SUM(o.total_amount), 2) AS total_revenue\n"
            "FROM customers c\n"
            "LEFT JOIN orders o ON o.customer_id = c.customer_id AND o.status != 'Cancelled'\n"
            "GROUP BY c.segment\n"
            "ORDER BY total_revenue DESC",
            "Compares customer count and total completed revenue by segment.",
        )

    if any(k in q for k in ("payment", "upi", "card", "wire", "pay method")):
        return (
            "SELECT payment_method,\n"
            "       COUNT(order_id) AS order_count,\n"
            "       ROUND(SUM(total_amount), 2) AS total_amount\n"
            "FROM orders\n"
            "GROUP BY payment_method\n"
            "ORDER BY total_amount DESC",
            "Summarizes order volume and value by payment method.",
        )

    if any(k in q for k in ("pending", "cancelled", "canceled", "completed", "status")):
        if "pending" in q:
            return (
                "SELECT o.order_id, c.full_name AS customer, o.order_date, "
                "o.status, o.total_amount\n"
                "FROM orders o\n"
                "JOIN customers c ON c.customer_id = o.customer_id\n"
                "WHERE o.status = 'Pending'\n"
                "ORDER BY o.order_date DESC",
                "Lists all pending orders with customer details.",
            )
        if "cancel" in q:
            return (
                "SELECT o.order_id, c.full_name AS customer, o.order_date, "
                "o.status, o.total_amount\n"
                "FROM orders o\n"
                "JOIN customers c ON c.customer_id = o.customer_id\n"
                "WHERE o.status = 'Cancelled'\n"
                "ORDER BY o.order_date DESC",
                "Lists all cancelled orders with customer details.",
            )
        return (
            "SELECT status,\n"
            "       COUNT(order_id) AS order_count,\n"
            "       ROUND(SUM(total_amount), 2) AS total_value\n"
            "FROM orders\n"
            "GROUP BY status\n"
            "ORDER BY order_count DESC",
            "Groups orders by fulfillment status with count and total value.",
        )

    if any(k in q for k in ("stock", "inventory", "low stock")):
        return (
            "SELECT product_name, category, unit_price, stock_qty\n"
            "FROM products\n"
            "ORDER BY stock_qty ASC\n"
            f"LIMIT {limit}",
            "Shows products sorted by lowest remaining stock quantity.",
        )

    if any(k in q for k in ("customer", "spender", "buyer")) and any(
        k in q for k in ("top", "best", "highest", "most", "revenue", "spend", "vip")
    ):
        return (
            "SELECT c.full_name AS customer,\n"
            "       c.city,\n"
            "       c.segment,\n"
            "       COUNT(o.order_id) AS orders,\n"
            "       ROUND(SUM(o.total_amount), 2) AS total_spent\n"
            "FROM customers c\n"
            "JOIN orders o ON o.customer_id = c.customer_id\n"
            "WHERE o.status != 'Cancelled'\n"
            "GROUP BY c.customer_id, c.full_name, c.city, c.segment\n"
            "ORDER BY total_spent DESC\n"
            f"LIMIT {limit}",
            f"Ranks top {limit} customers by total non-cancelled spend.",
        )

    if any(k in q for k in ("product", "item", "selling", "seller")) and any(
        k in q for k in ("top", "best", "popular", "highest", "most", "revenue", "sales", "sold")
    ):
        return (
            "SELECT p.product_name,\n"
            "       p.category,\n"
            "       SUM(oi.quantity) AS units_sold,\n"
            "       ROUND(SUM(oi.line_total), 2) AS total_revenue\n"
            "FROM order_items oi\n"
            "JOIN products p ON p.product_id = oi.product_id\n"
            "JOIN orders o ON o.order_id = oi.order_id\n"
            "WHERE o.status != 'Cancelled'\n"
            "GROUP BY p.product_id, p.product_name, p.category\n"
            "ORDER BY total_revenue DESC\n"
            f"LIMIT {limit}",
            f"Ranks top {limit} products by non-cancelled sales revenue.",
        )

    if any(k in q for k in ("average order", "aov", "summary", "kpi", "total revenue", "overview")):
        return (
            "SELECT COUNT(order_id) AS total_orders,\n"
            "       ROUND(SUM(total_amount), 2) AS total_revenue,\n"
            "       ROUND(AVG(total_amount), 2) AS avg_order_value,\n"
            "       ROUND(MAX(total_amount), 2) AS largest_order\n"
            "FROM orders\n"
            "WHERE status != 'Cancelled'",
            "Computes key order revenue KPIs excluding cancelled orders.",
        )

    if any(k in q for k in ("recent", "latest", "last")) and "order" in q:
        return (
            "SELECT o.order_id, c.full_name AS customer, o.order_date, o.status, "
            "o.payment_method, o.total_amount\n"
            "FROM orders o\n"
            "JOIN customers c ON c.customer_id = o.customer_id\n"
            "ORDER BY o.order_date DESC\n"
            f"LIMIT {limit}",
            f"Returns the {limit} most recent orders joined with customer names.",
        )

    if "order_item" in q or "line item" in q:
        return (
            "SELECT oi.item_id, oi.order_id, p.product_name, oi.quantity, oi.line_total\n"
            "FROM order_items oi\n"
            "JOIN products p ON p.product_id = oi.product_id\n"
            "ORDER BY oi.line_total DESC\n"
            f"LIMIT {max(limit, 25)}",
            "Lists order line items joined with product names.",
        )

    if "customer" in q:
        if any(k in q for k in ("how many", "count")):
            return (
                "SELECT COUNT(*) AS total_customers FROM customers",
                "Counts total customers in the database.",
            )
        return (
            "SELECT customer_id, full_name, city, segment, signup_date\n"
            "FROM customers\n"
            "ORDER BY signup_date DESC\n"
            f"LIMIT {max(limit, 25)}",
            "Lists customers ordered by most recent signup date.",
        )

    if "product" in q:
        if any(k in q for k in ("how many", "count")):
            return (
                "SELECT COUNT(*) AS total_products FROM products",
                "Counts total products in the catalog.",
            )
        return (
            "SELECT product_id, product_name, category, unit_price, stock_qty\n"
            "FROM products\n"
            "ORDER BY unit_price DESC\n"
            f"LIMIT {max(limit, 25)}",
            "Lists products sorted by unit price.",
        )

    if "order" in q:
        if any(k in q for k in ("how many", "count")):
            return (
                "SELECT COUNT(*) AS total_orders FROM orders",
                "Counts total orders in the database.",
            )
        return (
            "SELECT o.order_id, c.full_name AS customer, o.order_date, o.status, "
            "o.payment_method, o.total_amount\n"
            "FROM orders o\n"
            "JOIN customers c ON c.customer_id = o.customer_id\n"
            "ORDER BY o.order_date DESC\n"
            f"LIMIT {max(limit, 25)}",
            "Lists orders joined with customer names.",
        )

    return None


def _pick_best_table(question: str, tables: list[TableSchema]) -> TableSchema:
    tokens = {tok for tok in re.findall(r"[a-z0-9_]+", question.lower()) if tok not in _STOP_WORDS}
    best_table = tables[0]
    best_score = -1
    for tbl in tables:
        score = 0
        tbl_name = tbl.name.lower()
        if tbl_name in tokens or tbl_name.rstrip("s") in tokens:
            score += 5
        for col in tbl.columns:
            c_lower = col.name.lower()
            if c_lower in tokens:
                score += 2
            elif any(part in tokens for part in c_lower.split("_") if len(part) > 2):
                score += 1
        if score > best_score:
            best_score = score
            best_table = tbl
    return best_table


def _is_numeric_col_type(data_type: str) -> bool:
    upper = data_type.upper()
    return any(tok in upper for tok in ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC"))


_PREFERRED_METRIC_HINTS = (
    "total_amount",
    "revenue",
    "sales",
    "total",
    "amount",
    "profit",
    "price",
    "cost",
    "value",
    "salary",
    "score",
    "qty",
    "quantity",
)
_PREFERRED_DIM_HINTS = (
    "category",
    "region",
    "city",
    "department",
    "segment",
    "status",
    "payment",
    "product",
    "country",
    "state",
    "type",
    "channel",
    "brand",
    "month",
    "date",
    "year",
)
_SKIP_DIM_HINTS = ("_id", "id", "email", "phone", "zip", "postal", "uuid")


def _pick_metric_col(question_lower: str, numeric_cols: list[str]) -> str:
    """Pick the most relevant numeric metric column from question hints or common names."""
    for col in numeric_cols:
        c_lower = col.lower()
        if c_lower in question_lower or c_lower.replace("_", " ") in question_lower:
            return col
    for hint in _PREFERRED_METRIC_HINTS:
        for col in numeric_cols:
            if hint in col.lower():
                return col
    return numeric_cols[0]


def _pick_dimension_col(text_cols: list[str]) -> str | None:
    """Pick a low-cardinality-friendly categorical or date column for grouping."""
    candidates = [
        col
        for col in text_cols
        if col.lower() != "id"
        and not any(col.lower().endswith(h) or h in col.lower() for h in _SKIP_DIM_HINTS)
    ]
    pool = candidates or text_cols
    if not pool:
        return None
    for hint in _PREFERRED_DIM_HINTS:
        for col in pool:
            if hint in col.lower():
                return col
    return pool[0]


def _generate_generic_offline_sql(question: str, schema: SchemaOverview) -> tuple[str, str]:
    """Schema-agnostic fallback NL-to-SQL for any uploaded CSV, Excel, or SQLite DB."""
    if not schema.tables:
        raise SQLValidationError("No tables found in the active dataset.")

    q = question.lower().strip()
    limit = _extract_limit(q, default=15)
    table = _pick_best_table(q, schema.tables)
    q_table = _quote_ident(table.name)

    numeric_cols = [
        c.name
        for c in table.columns
        if _is_numeric_col_type(c.data_type)
        and not c.primary_key
        and not c.name.lower().endswith("_id")
    ]
    text_cols = [c.name for c in table.columns if not _is_numeric_col_type(c.data_type)]

    # Check explicit "by <column>" grouping
    group_col: str | None = None
    for col in table.columns:
        c_lower = col.name.lower()
        c_spaced = c_lower.replace("_", " ")
        if f"by {c_lower}" in q or f"by {c_spaced}" in q or f"per {c_spaced}" in q:
            group_col = col.name
            break

    if group_col and numeric_cols:
        val_col = _pick_metric_col(q, numeric_cols)
        agg = "AVG" if any(k in q for k in ("avg", "average", "mean")) else "SUM"
        q_grp = _quote_ident(group_col)
        q_val = _quote_ident(val_col)
        alias = f"{agg.lower()}_{val_col}"
        return (
            f"SELECT {q_grp}, ROUND({agg}({q_val}), 2) AS {_quote_ident(alias)}, "
            f"COUNT(*) AS row_count\n"
            f"FROM {q_table}\n"
            f"GROUP BY {q_grp}\n"
            f"ORDER BY {_quote_ident(alias)} DESC\n"
            f"LIMIT {limit}",
            f"Groups '{table.name}' by '{group_col}' and computes {agg} of '{val_col}'.",
        )

    if group_col:
        q_grp = _quote_ident(group_col)
        return (
            f"SELECT {q_grp}, COUNT(*) AS row_count\n"
            f"FROM {q_table}\n"
            f"GROUP BY {q_grp}\n"
            f"ORDER BY row_count DESC\n"
            f"LIMIT {limit}",
            f"Counts rows in '{table.name}' grouped by '{group_col}'.",
        )

    if any(k in q for k in ("how many", "count", "total rows")):
        return (
            f"SELECT COUNT(*) AS row_count FROM {q_table}",
            f"Counts total records in '{table.name}'.",
        )

    if numeric_cols and any(k in q for k in ("average", "avg", "mean", "sum", "total", "summary")):
        val_col = _pick_metric_col(q, numeric_cols)
        q_val = _quote_ident(val_col)
        dim_col = _pick_dimension_col(text_cols)
        if dim_col is not None:
            q_lbl = _quote_ident(dim_col)
            return (
                f"SELECT {q_lbl}, ROUND(SUM({q_val}), 2) AS {_quote_ident(f'total_{val_col}')}\n"
                f"FROM {q_table}\n"
                f"GROUP BY {q_lbl}\n"
                f"ORDER BY {_quote_ident(f'total_{val_col}')} DESC\n"
                f"LIMIT {limit}",
                f"Summarizes '{val_col}' grouped by '{dim_col}' in '{table.name}'.",
            )
        return (
            f"SELECT COUNT(*) AS row_count,\n"
            f"       ROUND(SUM({q_val}), 2) AS total_value,\n"
            f"       ROUND(AVG({q_val}), 2) AS avg_value\n"
            f"FROM {q_table}",
            f"Computes count, sum, and average of '{val_col}' in '{table.name}'.",
        )

    if numeric_cols and any(k in q for k in ("top", "highest", "largest", "max")):
        val_col = _pick_metric_col(q, numeric_cols)
        q_val = _quote_ident(val_col)
        return (
            f"SELECT * FROM {q_table}\nORDER BY {q_val} DESC\nLIMIT {limit}",
            f"Returns top {limit} rows from '{table.name}' ordered by '{val_col}'.",
        )

    if numeric_cols and any(k in q for k in ("lowest", "smallest", "min", "bottom")):
        val_col = _pick_metric_col(q, numeric_cols)
        q_val = _quote_ident(val_col)
        return (
            f"SELECT * FROM {q_table}\nORDER BY {q_val} ASC\nLIMIT {limit}",
            f"Returns lowest {limit} rows from '{table.name}' ordered by '{val_col}'.",
        )

    return (
        f"SELECT * FROM {q_table}\nLIMIT {min(50, max(limit, 20))}",
        f"Previews rows from '{table.name}' (switch to AI Mode for complex custom SQL).",
    )


def generate_offline_sql(question: str, schema: SchemaOverview) -> tuple[str, str]:
    """Generate a read-only SQLite SQL query offline without any API key."""
    table_names = {t.name.lower() for t in schema.tables}
    if {"customers", "products", "orders", "order_items"}.issubset(table_names):
        ecommerce_match = _generate_ecommerce_offline_sql(question)
        if ecommerce_match is not None:
            return ecommerce_match
    return _generate_generic_offline_sql(question, schema)


def _format_schema_for_llm(schema: SchemaOverview) -> str:
    blocks: list[str] = []
    for table in schema.tables:
        sample_notes = []
        for col in table.columns:
            if col.sample_values:
                joined = ", ".join(col.sample_values[:3])
                sample_notes.append(f"  - {col.name} ({col.data_type}): e.g. {joined}")
        samples_text = "\n".join(sample_notes)
        blocks.append(
            f"-- Table: {table.name} ({table.row_count} rows)\n{table.ddl}\n{samples_text}"
        )
    return "\n\n".join(blocks)


def _extract_sql_from_response(text: str) -> str:
    cleaned = text.strip()
    fence = re.search(r"```(?:sql)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    return cleaned


class OnlineSQLClient:
    """Unified OpenAI-compatible HTTPX client for Gemini, Groq, OpenAI, OpenRouter, and Ollama."""

    def __init__(self, config: LLMConfig, timeout: float = 25.0) -> None:
        self._config = config
        self._timeout = timeout

    def generate_sql(
        self,
        question: str,
        schema: SchemaOverview,
        previous_sql: str | None = None,
        error_message: str | None = None,
    ) -> str:
        """Call the configured LLM endpoint to produce a SQLite SELECT query."""
        url, model = self._config.resolved_endpoint()
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"

        system_prompt = (
            "You are SQL Copilot, an expert SQLite analytics engineer. "
            "Given a database schema and a user question, output ONLY a single valid "
            "read-only SQLite SELECT or WITH (CTE) query. "
            "Do NOT include explanations, markdown prose, or mutating SQL statements."
        )
        schema_text = _format_schema_for_llm(schema)
        user_prompt = f"Database Schema:\n{schema_text}\n\nQuestion: {question}"
        if previous_sql and error_message:
            user_prompt += (
                f"\n\nYour previous SQL failed:\n{previous_sql}\n"
                f"SQLite / Guard Error: {error_message}\n"
                "Fix the SQL query and return ONLY the corrected SQL."
            )

        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        with httpx.Client(timeout=self._timeout) as client:
            response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("LLM response did not include any choices.")
        content = str(choices[0].get("message", {}).get("content", ""))
        sql = _extract_sql_from_response(content)
        if not sql:
            raise RuntimeError("LLM returned an empty SQL query.")
        return sql


def generate_and_execute(
    question: str,
    session_id: str,
    db_manager: DBManager,
    config: LLMConfig,
    max_rows: int = 200,
    max_repairs: int = 2,
) -> QueryResult:
    """Translate natural language into SQL, execute safely, and self-heal on LLM errors."""
    schema = db_manager.get_schema(session_id)

    if config.mode == "offline":
        sql, explanation = generate_offline_sql(question, schema)
        safe_sql, columns, rows, truncated, elapsed_ms = db_manager.execute_readonly(
            session_id, sql, max_rows=max_rows
        )
        return QueryResult(
            question=question,
            sql=safe_sql,
            explanation=explanation,
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            execution_ms=elapsed_ms,
            cache_hit=False,
            mode_used="offline",
            repaired=False,
            chart=detect_chart_spec(columns, rows, question=question),
        )

    client = OnlineSQLClient(config)
    last_sql: str | None = None
    last_error: str | None = None

    for attempt in range(max_repairs + 1):
        candidate_sql = client.generate_sql(
            question=question,
            schema=schema,
            previous_sql=last_sql,
            error_message=last_error,
        )
        try:
            safe_sql, columns, rows, truncated, elapsed_ms = db_manager.execute_readonly(
                session_id, candidate_sql, max_rows=max_rows
            )
            repaired = attempt > 0
            explanation = (
                f"Generated by {config.mode} and auto-repaired after {attempt} retry."
                if repaired
                else f"Generated by {config.mode} using schema-aware DDL context."
            )
            return QueryResult(
                question=question,
                sql=safe_sql,
                explanation=explanation,
                columns=columns,
                rows=rows,
                row_count=len(rows),
                truncated=truncated,
                execution_ms=elapsed_ms,
                cache_hit=False,
                mode_used=config.mode,
                repaired=repaired,
                chart=detect_chart_spec(columns, rows, question=question),
            )
        except (SQLValidationError, sqlite3.Error) as exc:
            last_sql = candidate_sql
            last_error = str(exc)
            if attempt >= max_repairs:
                raise

    raise RuntimeError("Unexpected SQL generation state.")
