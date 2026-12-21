"""Tests for offline NL-to-SQL engine, chart detection, and LLM self-repair."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import patch

import pytest

from sql_copilot.db_manager import DBManager, detect_chart_spec
from sql_copilot.nl_to_sql import (
    LLMConfig,
    OnlineSQLClient,
    generate_and_execute,
    generate_offline_sql,
)


@pytest.fixture
def manager() -> Generator[DBManager, None, None]:
    db = DBManager()
    db.load_demo("test")
    yield db
    db.cleanup()


class TestOfflineNLToSQL:
    @pytest.mark.parametrize(
        "question,expected_chart",
        [
            ("Monthly revenue trend", "line"),
            ("Revenue by product category", "bar"),
            ("Top 5 customers by spend", "bar"),
            ("Orders by payment method", "bar"),
            ("Low stock products", "bar"),
        ],
    )
    def test_demo_queries_execute_and_detect_chart(
        self,
        manager: DBManager,
        question: str,
        expected_chart: str,
    ) -> None:
        result = generate_and_execute(
            question=question,
            session_id="test",
            db_manager=manager,
            config=LLMConfig(mode="offline"),
        )
        assert result.row_count > 0
        assert result.mode_used == "offline"
        assert "LIMIT" in result.sql
        assert result.chart is not None
        assert result.chart.chart_type == expected_chart

    def test_generic_csv_fallback_queries(self, manager: DBManager) -> None:
        csv_bytes = b"region,sales\nNorth,120\nSouth,250\nNorth,80\nWest,190\n"
        schema = manager.ingest_file("csv_sess", "regional_sales.csv", csv_bytes)
        sql, _ = generate_offline_sql("total sales by region", schema)
        assert "GROUP BY" in sql
        safe_sql, cols, rows, _, _ = manager.execute_readonly("csv_sess", sql)
        assert "LIMIT" in safe_sql
        assert cols[0] == "region"
        assert len(rows) == 3

    def test_chart_spec_returns_none_for_single_row(self) -> None:
        assert detect_chart_spec(["total_orders", "total_revenue"], [[10, 500.0]]) is None


class TestOnlineSelfRepair:
    def test_retries_and_repairs_bad_sql(self, manager: DBManager) -> None:
        responses = [
            "SELECT nonexistent_column FROM customers",
            "SELECT city, COUNT(*) AS customer_count FROM customers GROUP BY city",
        ]
        with patch.object(OnlineSQLClient, "generate_sql", side_effect=responses) as mock_gen:
            result = generate_and_execute(
                question="customers by city",
                session_id="test",
                db_manager=manager,
                config=LLMConfig(mode="openai", api_key="sk-test"),
                max_repairs=2,
            )
        assert mock_gen.call_count == 2
        assert result.repaired is True
        assert result.mode_used == "openai"
        assert result.row_count > 0
