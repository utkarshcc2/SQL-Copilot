# SQL Copilot

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Open%20App-059669?logo=render&logoColor=white)](https://sql-copilot-c3pu.onrender.com/)
[![CI](https://github.com/utkarshcc2/SQL-Copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/utkarshcc2/SQL-Copilot/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-Read--Only%20Guard-003B57?logo=sqlite&logoColor=white)
![Chart.js](https://img.shields.io/badge/Chart.js-Auto%20Charts-059669?logo=chartdotjs&logoColor=white)

> **🚀 Live Web App:** **https://sql-copilot-c3pu.onrender.com/**  
> *(Hosted on Render Free Tier — works immediately in **Offline Mode** with the built-in 4-table E-Commerce Demo DB or your own CSV/Excel/SQLite uploads; first request after inactivity may take ~30–50s to wake.)*

A schema-aware **Text-to-SQL & AI Data Analytics** web application inspired by Vanna, styled in a crisp **Warm Light BI Mode** (`#F8FAFC` canvas, elevated white cards, emerald/teal accents).

Ask questions in plain English against the built-in 4-table E-Commerce SQLite database—or upload your own **CSV**, **Excel (`.xlsx`)**, or **SQLite (`.db`)** files—with zero API key required in **Offline Mode** and optional online LLM providers (**Gemini**, **Groq**, **OpenAI**, **OpenRouter**, **Ollama**) featuring self-healing SQL retries.

## Screenshot

### Warm Light BI Workspace — Schema Explorer, Generated SQL, Auto Chart & Results
![SQL Copilot Live Dashboard](docs/screenshots/dashboard-live.png)

## Architecture Overview

```mermaid
flowchart LR
    U["Demo DB / CSV / Excel / SQLite Upload"] --> DB["DBManager: Schema DDL + Sample Profiling"]
    DB --> GEN{"Offline NL-to-SQL or Online LLM"}
    GEN -- "Self-Healing Retry" --> GUARD["Read-Only SQL Guard (SELECT / WITH + LIMIT)"]
    GUARD --> CACHE["TTL Query Cache + Sliding-Window Rate Limiter"]
    CACHE --> RO["SQLite Read-Only Execution (?mode=ro)"]
    RO --> UI["Generated SQL + Auto Chart (Bar/Line/Pie) + Table + CSV Export"]
```

## Key Features

- **Read-Only SQL Guard (`sql_guard.py`)**: Allows only single `SELECT` / `WITH` queries, strips comments and string literals before keyword checks, blocks `DROP`/`DELETE`/`UPDATE`/`INSERT`/`ALTER`/`PRAGMA` and multi-statement `;`, and enforces a `LIMIT` cap. Executed over SQLite `?mode=ro` + `PRAGMA query_only = ON` for defense in depth.
- **Schema Explorer & Ingestion (`db_manager.py`)**: Profiles tables, row counts, DDL, column types, `PK`/`FK` relationships, and sample values. Supports instant Demo DB loading plus CSV, Excel (`.xlsx`/`.xlsm`), and SQLite (`.db`/`.sqlite`) uploads with automatic type inference.
- **Dual-Mode NL-to-SQL (`nl_to_sql.py`)**:
  - **Offline Mode (default, zero API key)**: Rich analytical intents for the E-Commerce Demo DB plus schema-agnostic fallback SQL generation for any uploaded dataset.
  - **Online AI Mode (optional)**: Unified `httpx` client for Gemini, Groq, OpenAI, OpenRouter, and Ollama with a self-healing retry loop (up to 2 repairs using SQLite/guard error feedback).
- **Performance & Safety (`cache_limiter.py`)**: Thread-safe `TTLQueryCache` (invalidated automatically on upload/mode change/reset) and per-session `SlidingWindowRateLimiter` (30 requests/minute).
- **Interactive BI Frontend (`frontend/`)**: Editable Generated SQL box with Copy, Run Edited SQL, Read-Only/Cache Hit/Auto-Repaired/timing badges, auto-detected **Chart.js** visualizations (`Bar` / `Line` / `Pie`), sticky-header results table, and **Export CSV**.

## Quickstart (Local)

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # macOS / Linux

pip install -e ".[dev]"
uvicorn sql_copilot.server:app --reload
```

Open `http://127.0.0.1:8000` in your browser.

## API Endpoints

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/health` | Health check probe |
| `POST` | `/api/demo` | Load built-in 4-table E-Commerce Demo DB |
| `POST` | `/api/ingest` | Upload CSV, Excel (`.xlsx`), or SQLite (`.db`) |
| `GET` | `/api/schema` | Profiled schema DDL, row counts, PK/FK metadata |
| `POST` | `/api/query` | Natural-language to SQL + cached read-only execution |
| `POST` | `/api/execute` | Run user-edited SQL through Read-Only Guard |
| `GET/POST` | `/api/mode` | Inspect or switch Offline / AI LLM mode |
| `POST` | `/api/reset` | Reset session to Demo DB & Offline Mode |
| `GET` | `/api/stats` | Session cache, row, and rate-limit telemetry |

## Testing & Quality Checks

```bash
ruff check src tests
mypy src tests --strict
pytest -v --tb=short
```
