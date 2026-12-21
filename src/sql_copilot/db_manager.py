"""Session-scoped SQLite database manager, ingestion, profiling, and chart detection."""

from __future__ import annotations

import csv
import io
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from sql_copilot.models import ChartSpec, ColumnInfo, SchemaOverview, TableSchema
from sql_copilot.sample_db import create_sample_ecommerce_db
from sql_copilot.sql_guard import validate_readonly_sql

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB safety limit
_DATE_VALUE_RE = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?")
_DATE_NAME_TOKENS = ("date", "month", "year", "week", "day", "quarter", "time", "period")
_PIE_HINT_TOKENS = ("share", "proportion", "percentage", "breakdown", "distribution", "pie")
_RANK_HINT_TOKENS = ("top", "highest", "lowest", "best", "worst", "rank", "leading")
_SQLITE_EXTS = {".db", ".sqlite", ".sqlite3"}
_EXCEL_EXTS = {".xlsx", ".xlsm"}


def _sanitize_identifier(raw: str, fallback: str) -> str:
    """Convert arbitrary header/sheet/file names into safe SQLite identifiers."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw.strip().lower()).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned[:64]


def _dedupe_identifiers(names: list[str], prefix: str = "col") -> list[str]:
    """Sanitize and ensure uniqueness of a list of SQLite identifiers."""
    seen: dict[str, int] = {}
    result: list[str] = []
    for idx, raw in enumerate(names, start=1):
        base = _sanitize_identifier(raw, f"{prefix}_{idx}")
        count = seen.get(base, 0)
        if count == 0:
            seen[base] = 1
            result.append(base)
        else:
            seen[base] = count + 1
            result.append(f"{base}_{count + 1}")
    return result


def _quote_ident(ident: str) -> str:
    """Safely double-quote a SQLite identifier."""
    return '"' + ident.replace('"', '""') + '"'


def _infer_sql_type(values: list[Any]) -> str:
    """Infer SQLite column affinity from sample cell values."""
    non_empty = [v for v in values if v is not None and str(v).strip() != ""]
    if not non_empty:
        return "TEXT"

    all_int = True
    all_float = True
    for item in non_empty[:200]:
        if isinstance(item, bool):
            return "TEXT"
        if isinstance(item, int):
            continue
        if isinstance(item, float):
            all_int = False
            continue
        text = str(item).strip().replace(",", "")
        try:
            int(text)
            continue
        except ValueError:
            all_int = False
        try:
            float(text)
        except ValueError:
            all_float = False
            break

    if all_int:
        return "INTEGER"
    if all_float:
        return "REAL"
    return "TEXT"


def _coerce_value(raw: Any, sql_type: str) -> Any:
    """Convert raw CSV/Excel cell value to match inferred SQLite column type."""
    if raw is None:
        return None
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped == "":
            return None
        if sql_type == "INTEGER":
            try:
                return int(stripped.replace(",", ""))
            except ValueError:
                return stripped
        if sql_type == "REAL":
            try:
                return float(stripped.replace(",", ""))
            except ValueError:
                return stripped
        return stripped
    if sql_type == "TEXT":
        return str(raw)
    return raw


def _is_numeric_value(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def detect_chart_spec(
    columns: list[str],
    rows: list[list[Any]],
    question: str | None = None,
) -> ChartSpec | None:
    """Infer a sensible Chart.js visualization spec from tabular query results."""
    if len(rows) < 2 or len(columns) < 2:
        return None

    numeric_indices: list[int] = []
    non_numeric_indices: list[int] = []

    for col_idx in range(len(columns)):
        col_values = [
            row[col_idx] for row in rows if col_idx < len(row) and row[col_idx] is not None
        ]
        if col_values and all(_is_numeric_value(v) for v in col_values):
            numeric_indices.append(col_idx)
        else:
            non_numeric_indices.append(col_idx)

    if not numeric_indices:
        return None

    # Prefer non-ID numeric columns as plotted values
    value_indices = [
        idx
        for idx in numeric_indices
        if not columns[idx].lower().endswith("_id") and columns[idx].lower() != "id"
    ]
    if not value_indices:
        return None
    # Avoid squashing a small count bar next to a large currency/sum metric on one axis
    primary_metrics = [
        idx
        for idx in value_indices
        if columns[idx].lower() not in {"row_count", "order_count", "orders"}
    ]
    value_indices = primary_metrics[:2] if primary_metrics else value_indices[:3]

    if non_numeric_indices:
        label_idx = non_numeric_indices[0]
    else:
        label_idx = numeric_indices[0]
        value_indices = [idx for idx in value_indices if idx != label_idx]
        if not value_indices:
            return None

    label_col = columns[label_idx]
    value_cols = [columns[idx] for idx in value_indices]
    label_lower = label_col.lower()
    sample_labels = [str(row[label_idx]) for row in rows[:8] if row[label_idx] is not None]
    q_lower = (question or "").lower()

    is_temporal = any(tok in label_lower for tok in _DATE_NAME_TOKENS) or (
        bool(sample_labels) and all(_DATE_VALUE_RE.match(lbl) for lbl in sample_labels)
    )

    if is_temporal:
        chart_type: str = "line"
    elif (
        len(value_cols) == 1
        and len(rows) <= 6
        and all(
            (row[value_indices[0]] is None) or float(row[value_indices[0]]) >= 0 for row in rows
        )
        and (
            any(tok in q_lower for tok in _PIE_HINT_TOKENS)
            or not any(tok in q_lower for tok in _RANK_HINT_TOKENS)
        )
    ):
        chart_type = "pie" if any(tok in q_lower for tok in _PIE_HINT_TOKENS) else "bar"
    else:
        chart_type = "bar"

    metric_label = ", ".join(col.replace("_", " ").title() for col in value_cols)
    dim_label = label_col.replace("_", " ").title()
    title = f"{metric_label} by {dim_label}"

    # Cast strictly for mypy Literal["bar", "line", "pie"]
    if chart_type == "line":
        return ChartSpec(
            chart_type="line",
            label_column=label_col,
            value_columns=value_cols,
            title=title,
        )
    if chart_type == "pie":
        return ChartSpec(
            chart_type="pie",
            label_column=label_col,
            value_columns=value_cols,
            title=title,
        )
    return ChartSpec(
        chart_type="bar",
        label_column=label_col,
        value_columns=value_cols,
        title=title,
    )


@dataclass
class SessionDB:
    """Active SQLite database backing a single user session."""

    session_id: str
    source_name: str
    db_path: Path
    lock: threading.RLock = field(default_factory=threading.RLock)


class DBManager:
    """Manages session-scoped SQLite databases with safe read-only execution."""

    def __init__(self) -> None:
        self._base_dir = Path(tempfile.mkdtemp(prefix="sql_copilot_"))
        self._lock = threading.RLock()
        self._sessions: dict[str, SessionDB] = {}

    def _safe_session_key(self, session_id: str) -> str:
        return _sanitize_identifier(session_id, "default")

    def _new_db_path(self, session_id: str) -> Path:
        key = self._safe_session_key(session_id)
        return self._base_dir / f"{key}_{time.time_ns()}.db"

    def _remove_file_quietly(self, path: Path) -> None:
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass

    def _swap_session_db(self, session_id: str, source_name: str, new_path: Path) -> SessionDB:
        with self._lock:
            existing = self._sessions.get(session_id)
            if existing is not None:
                with existing.lock:
                    old_path = existing.db_path
                    existing.db_path = new_path
                    existing.source_name = source_name
                self._remove_file_quietly(old_path)
                return existing
            session = SessionDB(session_id=session_id, source_name=source_name, db_path=new_path)
            self._sessions[session_id] = session
            return session

    def get_or_create_session(self, session_id: str = "default") -> SessionDB:
        """Return existing session DB, or initialize it with the E-Commerce demo DB."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is not None and session.db_path.exists():
                return session
        self.load_demo(session_id)
        with self._lock:
            return self._sessions[session_id]

    def load_demo(self, session_id: str = "default") -> SchemaOverview:
        """Load the built-in 4-table E-Commerce demo SQLite database."""
        db_path = self._new_db_path(session_id)
        conn = sqlite3.connect(str(db_path))
        try:
            create_sample_ecommerce_db(conn)
        finally:
            conn.close()
        self._swap_session_db(session_id, "E-Commerce Demo DB", db_path)
        return self.get_schema(session_id)

    def reset_session(self, session_id: str = "default") -> SchemaOverview:
        """Reset session back to a fresh Demo DB."""
        return self.load_demo(session_id)

    def _create_table_from_rows(
        self,
        conn: sqlite3.Connection,
        table_name: str,
        headers: list[str],
        data_rows: list[list[Any]],
    ) -> None:
        if not headers:
            return
        safe_table = _sanitize_identifier(table_name, "uploaded_table")
        safe_cols = _dedupe_identifiers(headers)
        col_count = len(safe_cols)

        normalized_rows: list[list[Any]] = []
        for row in data_rows:
            padded = list(row[:col_count]) + [None] * max(0, col_count - len(row))
            if all(v is None or str(v).strip() == "" for v in padded):
                continue
            normalized_rows.append(padded)

        col_types = [
            _infer_sql_type([row[i] for row in normalized_rows]) for i in range(col_count)
        ]

        cols_ddl = ", ".join(
            f"{_quote_ident(col)} {col_type}"
            for col, col_type in zip(safe_cols, col_types, strict=True)
        )
        conn.execute(f"DROP TABLE IF EXISTS {_quote_ident(safe_table)}")
        conn.execute(f"CREATE TABLE {_quote_ident(safe_table)} ({cols_ddl})")

        if normalized_rows:
            placeholders = ", ".join("?" for _ in safe_cols)
            typed_rows = [
                tuple(
                    _coerce_value(row[i], col_types[i])
                    for i in range(col_count)
                )
                for row in normalized_rows
            ]
            conn.executemany(
                f"INSERT INTO {_quote_ident(safe_table)} VALUES ({placeholders})",
                typed_rows,
            )

    def ingest_file(self, session_id: str, filename: str, content: bytes) -> SchemaOverview:
        """Ingest a CSV, Excel (.xlsx/.xlsm), or SQLite (.db/.sqlite) upload."""
        if not content:
            raise ValueError("Uploaded file is empty.")
        if len(content) > MAX_UPLOAD_BYTES:
            raise ValueError("Uploaded file exceeds the 25 MB limit.")

        path_obj = Path(filename or "upload.csv")
        suffix = path_obj.suffix.lower()
        new_db_path = self._new_db_path(session_id)

        try:
            if suffix == ".csv":
                self._ingest_csv(new_db_path, path_obj.stem, content)
            elif suffix in _EXCEL_EXTS:
                self._ingest_excel(new_db_path, path_obj.stem, content)
            elif suffix in _SQLITE_EXTS:
                self._ingest_sqlite(new_db_path, content)
            else:
                raise ValueError(
                    f"Unsupported file type '{suffix}'. "
                    "Please upload a CSV, Excel (.xlsx), or SQLite (.db) file."
                )
        except Exception:
            self._remove_file_quietly(new_db_path)
            raise

        self._swap_session_db(session_id, path_obj.name, new_db_path)
        return self.get_schema(session_id)

    def _ingest_csv(self, db_path: Path, stem: str, content: bytes) -> None:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("latin-1")

        reader = csv.reader(io.StringIO(text))
        rows = list(reader)
        if not rows or not any(cell.strip() for cell in rows[0]):
            raise ValueError("CSV file must include a non-empty header row.")

        headers = [cell if cell.strip() else f"col_{i}" for i, cell in enumerate(rows[0], start=1)]
        data_rows: list[list[Any]] = [list(r) for r in rows[1:]]

        conn = sqlite3.connect(str(db_path))
        try:
            self._create_table_from_rows(conn, stem, headers, data_rows)
            conn.commit()
        finally:
            conn.close()

    def _ingest_excel(self, db_path: Path, stem: str, content: bytes) -> None:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        conn = sqlite3.connect(str(db_path))
        tables_created = 0
        try:
            used_names: set[str] = set()
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
                if not all_rows:
                    continue
                first_row = all_rows[0]
                if not any(cell is not None and str(cell).strip() != "" for cell in first_row):
                    continue
                headers = [
                    str(cell) if cell is not None and str(cell).strip() != "" else f"col_{i}"
                    for i, cell in enumerate(first_row, start=1)
                ]
                base_name = _sanitize_identifier(sheet_name or stem, f"sheet_{tables_created + 1}")
                table_name = base_name
                idx = 2
                while table_name in used_names:
                    table_name = f"{base_name}_{idx}"
                    idx += 1
                used_names.add(table_name)
                self._create_table_from_rows(conn, table_name, headers, all_rows[1:])
                tables_created += 1

            if tables_created == 0:
                raise ValueError("Excel workbook contains no non-empty sheets with headers.")
            conn.commit()
        finally:
            wb.close()
            conn.close()

    def _ingest_sqlite(self, db_path: Path, content: bytes) -> None:
        db_path.write_bytes(content)
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            if not tables:
                raise ValueError("Uploaded SQLite database contains no user tables.")
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Invalid SQLite database file: {exc}") from exc
        finally:
            conn.close()

    def _connect_readonly(self, db_path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        conn.execute("PRAGMA query_only = ON")
        return conn

    def get_schema(self, session_id: str = "default") -> SchemaOverview:
        """Profile tables, DDL, row counts, PK/FK metadata, and sample values."""
        session = self.get_or_create_session(session_id)
        with session.lock:
            conn = self._connect_readonly(session.db_path)
            try:
                table_rows = conn.execute(
                    "SELECT name, sql FROM sqlite_master "
                    "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                    "ORDER BY name"
                ).fetchall()

                tables: list[TableSchema] = []
                for tbl_name, ddl in table_rows:
                    q_tbl = _quote_ident(tbl_name)
                    row_count = int(conn.execute(f"SELECT COUNT(*) FROM {q_tbl}").fetchone()[0])

                    fk_rows = conn.execute(f"PRAGMA foreign_key_list({q_tbl})").fetchall()
                    fk_map: dict[str, str] = {}
                    for fk in fk_rows:
                        from_col = str(fk[3])
                        ref_table = str(fk[2])
                        ref_col = str(fk[4]) if fk[4] else ""
                        fk_map[from_col] = f"{ref_table}.{ref_col}" if ref_col else ref_table

                    col_rows = conn.execute(f"PRAGMA table_info({q_tbl})").fetchall()
                    columns: list[ColumnInfo] = []
                    for col in col_rows:
                        col_name = str(col[1])
                        col_type = str(col[2] or "TEXT")
                        nullable = not bool(col[3])
                        primary_key = bool(col[5])
                        q_col = _quote_ident(col_name)
                        stats_row = conn.execute(
                            f"SELECT COUNT(DISTINCT {q_col}), "
                            f"SUM(CASE WHEN {q_col} IS NULL OR TRIM(CAST({q_col} AS TEXT)) = '' "
                            f"THEN 1 ELSE 0 END) "
                            f"FROM {q_tbl}"
                        ).fetchone()
                        distinct_count = int(stats_row[0] or 0) if stats_row else 0
                        null_count = int(stats_row[1] or 0) if stats_row else 0

                        top_rows = conn.execute(
                            f"SELECT {q_col}, COUNT(*) AS cnt FROM {q_tbl} "
                            f"WHERE {q_col} IS NOT NULL AND TRIM(CAST({q_col} AS TEXT)) != '' "
                            f"GROUP BY {q_col} ORDER BY cnt DESC, {q_col} ASC LIMIT 3"
                        ).fetchall()
                        top_values = [(str(r[0])[:40], int(r[1])) for r in top_rows]
                        samples = [val for val, _ in top_values]

                        min_value: str | None = None
                        max_value: str | None = None
                        avg_value: float | None = None
                        is_num_col = any(
                            tok in col_type.upper()
                            for tok in ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC")
                        )
                        if is_num_col:
                            num_row = conn.execute(
                                f"SELECT MIN({q_col}), MAX({q_col}), AVG({q_col}) "
                                f"FROM {q_tbl} WHERE {q_col} IS NOT NULL"
                            ).fetchone()
                            if num_row and num_row[0] is not None:
                                min_value = str(round(float(num_row[0]), 2)).removesuffix(".0")
                            if num_row and num_row[1] is not None:
                                max_value = str(round(float(num_row[1]), 2)).removesuffix(".0")
                            if num_row and num_row[2] is not None:
                                avg_value = round(float(num_row[2]), 2)
                        else:
                            mm_row = conn.execute(
                                f"SELECT MIN({q_col}), MAX({q_col}) FROM {q_tbl} "
                                f"WHERE {q_col} IS NOT NULL AND TRIM(CAST({q_col} AS TEXT)) != ''"
                            ).fetchone()
                            if mm_row and mm_row[0] is not None:
                                min_value = str(mm_row[0])[:32]
                            if mm_row and mm_row[1] is not None:
                                max_value = str(mm_row[1])[:32]

                        columns.append(
                            ColumnInfo(
                                name=col_name,
                                data_type=col_type,
                                nullable=nullable,
                                primary_key=primary_key,
                                foreign_key=fk_map.get(col_name),
                                sample_values=samples,
                                distinct_count=distinct_count,
                                null_count=null_count,
                                min_value=min_value,
                                max_value=max_value,
                                avg_value=avg_value,
                                top_values=top_values,
                            )
                        )

                    tables.append(
                        TableSchema(
                            name=tbl_name,
                            row_count=row_count,
                            ddl=str(ddl or ""),
                            columns=columns,
                        )
                    )

                return SchemaOverview(
                    session_id=session.session_id,
                    source_name=session.source_name,
                    tables=tables,
                )
            finally:
                conn.close()

    def execute_readonly(
        self,
        session_id: str,
        sql: str,
        max_rows: int = 200,
    ) -> tuple[str, list[str], list[list[Any]], bool, float]:
        """Validate and execute a read-only SQL query against the session DB."""
        safe_sql = validate_readonly_sql(sql, max_rows=max_rows)
        session = self.get_or_create_session(session_id)
        with session.lock:
            conn = self._connect_readonly(session.db_path)
            try:
                started = time.perf_counter()
                cursor = conn.execute(safe_sql)
                raw_rows = cursor.fetchmany(max_rows + 1)
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                columns = [desc[0] for desc in (cursor.description or ())]
                truncated = len(raw_rows) > max_rows
                rows = [list(r) for r in raw_rows[:max_rows]]
                return safe_sql, columns, rows, truncated, elapsed_ms
            finally:
                conn.close()

    def cleanup(self) -> None:
        """Remove all temporary session database files."""
        with self._lock:
            self._sessions.clear()
        shutil.rmtree(self._base_dir, ignore_errors=True)
