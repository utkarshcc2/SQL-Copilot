"""Integration tests for FastAPI endpoints in sql_copilot.server."""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

from sql_copilot import server

client = TestClient(server.app)


def test_health_and_frontend_served() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    home = client.get("/")
    assert home.status_code == 200
    assert "SQL Copilot" in home.text


def test_schema_includes_fk_and_row_counts() -> None:
    resp = client.get("/api/schema", params={"session_id": "srv_schema"})
    assert resp.status_code == 200
    data = resp.json()
    table_names = {t["name"] for t in data["tables"]}
    assert table_names == {"customers", "products", "orders", "order_items"}

    orders = next(t for t in data["tables"] if t["name"] == "orders")
    cust_col = next(c for c in orders["columns"] if c["name"] == "customer_id")
    assert cust_col["foreign_key"] == "customers.customer_id"
    assert cust_col["distinct_count"] >= 1
    assert cust_col["null_count"] == 0
    amt_col = next(c for c in orders["columns"] if c["name"] == "total_amount")
    assert amt_col["min_value"] is not None
    assert amt_col["max_value"] is not None
    assert amt_col["avg_value"] is not None
    status_col = next(c for c in orders["columns"] if c["name"] == "status")
    assert len(status_col["top_values"]) >= 1


def test_query_caching_and_direct_execute_guard() -> None:
    sid = "srv_cache"
    client.post("/api/reset", params={"session_id": sid})

    first = client.post("/api/query", json={"session_id": sid, "question": "Monthly revenue trend"})
    assert first.status_code == 200
    assert first.json()["cache_hit"] is False
    assert first.json()["chart"]["chart_type"] == "line"

    second = client.post(
        "/api/query",
        json={"session_id": sid, "question": "Monthly revenue trend"},
    )
    assert second.status_code == 200
    assert second.json()["cache_hit"] is True

    blocked = client.post("/api/execute", json={"session_id": sid, "sql": "DROP TABLE orders"})
    assert blocked.status_code == 400
    assert "SELECT" in blocked.json()["detail"] or "Forbidden" in blocked.json()["detail"]

    ok_direct = client.post(
        "/api/execute",
        json={
            "session_id": sid,
            "sql": "SELECT city, COUNT(*) AS cnt FROM customers GROUP BY city",
        },
    )
    assert ok_direct.status_code == 200
    assert ok_direct.json()["row_count"] >= 1


def test_ingest_csv_excel_and_sqlite(tmp_path: Path) -> None:
    sid = "srv_ingest"

    # CSV
    csv_resp = client.post(
        "/api/ingest",
        data={"session_id": sid},
        files={"file": ("sales.csv", b"region,amount\nEast,100\nWest,250\n", "text/csv")},
    )
    assert csv_resp.status_code == 200
    assert csv_resp.json()["tables"][0]["name"] == "sales"

    # Excel (.xlsx)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Metrics"
    ws.append(["quarter", "revenue"])
    ws.append(["Q1", 1200])
    ws.append(["Q2", 1850])
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_resp = client.post(
        "/api/ingest",
        data={"session_id": sid},
        files={
            "file": (
                "metrics.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert xlsx_resp.status_code == 200
    assert xlsx_resp.json()["tables"][0]["name"] == "metrics"

    # SQLite (.db)
    db_file = tmp_path / "custom.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT, price REAL)")
    conn.execute("INSERT INTO items VALUES (1, 'Widget', 19.99)")
    conn.commit()
    conn.close()
    db_resp = client.post(
        "/api/ingest",
        data={"session_id": sid},
        files={"file": ("custom.db", db_file.read_bytes(), "application/octet-stream")},
    )
    assert db_resp.status_code == 200
    assert db_resp.json()["tables"][0]["name"] == "items"


def test_mode_switch_validation_and_reset() -> None:
    sid = "srv_mode"
    bad = client.post("/api/mode", params={"session_id": sid}, json={"mode": "openai"})
    assert bad.status_code == 400

    ollama = client.post("/api/mode", params={"session_id": sid}, json={"mode": "ollama"})
    assert ollama.status_code == 200
    assert ollama.json()["mode"] == "ollama"

    reset = client.post("/api/reset", params={"session_id": sid})
    assert reset.status_code == 200
    assert reset.json()["source_name"] == "E-Commerce Demo DB"

    mode_after = client.get("/api/mode", params={"session_id": sid})
    assert mode_after.status_code == 200
    assert mode_after.json()["mode"] == "offline"


def test_stats_endpoint() -> None:
    resp = client.get("/api/stats", params={"session_id": "srv_stats"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["table_count"] == 4
    assert data["mode"] == "offline"
