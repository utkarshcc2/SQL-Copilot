"""Tests for read-only SQL guardrails."""

from __future__ import annotations

import pytest

from sql_copilot.sql_guard import SQLValidationError, validate_readonly_sql


class TestSQLGuard:
    def test_allows_select_and_appends_limit(self) -> None:
        result = validate_readonly_sql("SELECT * FROM customers", max_rows=50)
        assert result == "SELECT * FROM customers\nLIMIT 50"

    def test_allows_with_cte(self) -> None:
        sql = "WITH top_c AS (SELECT * FROM customers) SELECT * FROM top_c LIMIT 10"
        assert validate_readonly_sql(sql, max_rows=100) == sql

    def test_caps_excessive_limit(self) -> None:
        sql = "SELECT * FROM orders LIMIT 5000"
        result = validate_readonly_sql(sql, max_rows=200)
        assert "LIMIT 200" in result
        assert "5000" not in result

    def test_preserves_smaller_limit(self) -> None:
        sql = "SELECT * FROM orders LIMIT 5"
        assert validate_readonly_sql(sql, max_rows=200) == sql

    def test_strips_markdown_code_fences_and_trailing_semicolon(self) -> None:
        raw = "```sql\nSELECT city FROM customers;\n```"
        assert validate_readonly_sql(raw, max_rows=25) == "SELECT city FROM customers\nLIMIT 25"

    def test_ignores_forbidden_words_inside_string_literals_and_comments(self) -> None:
        sql = "SELECT 'DROP TABLE users' AS note FROM customers -- DELETE FROM orders"
        result = validate_readonly_sql(sql, max_rows=10)
        assert result.startswith("SELECT 'DROP TABLE users'")

    def test_caps_outer_limit_ignoring_comment_limit(self) -> None:
        sql = "/* LIMIT 5 */ SELECT * FROM order_items LIMIT 9999"
        result = validate_readonly_sql(sql, max_rows=200)
        assert result == "/* LIMIT 5 */ SELECT * FROM order_items LIMIT 200"

    def test_appends_outer_limit_when_limit_only_inside_cte(self) -> None:
        sql = "WITH a AS (SELECT * FROM orders LIMIT 5) SELECT * FROM a CROSS JOIN order_items"
        result = validate_readonly_sql(sql, max_rows=200)
        assert result.endswith("\nLIMIT 200")

    def test_preserves_trailing_comment_when_capping_limit(self) -> None:
        sql = "SELECT * FROM orders LIMIT 5000 -- cap this"
        result = validate_readonly_sql(sql, max_rows=100)
        assert result == "SELECT * FROM orders LIMIT 100 -- cap this"

    @pytest.mark.parametrize(
        "bad_sql",
        [
            "",
            "   ;  ",
            "DROP TABLE customers",
            "DELETE FROM orders WHERE order_id = 1",
            "UPDATE customers SET city = 'X'",
            "INSERT INTO customers VALUES (99, 'a', 'b', 'c', 'd', 'e')",
            "ALTER TABLE customers ADD COLUMN x TEXT",
            "PRAGMA table_info(customers)",
            "SELECT * FROM customers; DROP TABLE customers;",
            "SELECT 1 UNION SELECT 2; DELETE FROM orders",
        ],
    )
    def test_blocks_unsafe_statements(self, bad_sql: str) -> None:
        with pytest.raises(SQLValidationError):
            validate_readonly_sql(bad_sql)

    def test_rejects_non_positive_max_rows(self) -> None:
        with pytest.raises(ValueError, match="max_rows must be positive"):
            validate_readonly_sql("SELECT 1", max_rows=0)
