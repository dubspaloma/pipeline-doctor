"""Custom tools the agent uses to investigate a pipeline workspace.

A workspace is a directory containing:
    logs/          pipeline run logs (*.log)
    warehouse.db   a SQLite database standing in for the warehouse

All tools are read-only against the warehouse: run_query rejects anything
that isn't a SELECT/WITH/EXPLAIN/PRAGMA statement, so the agent can
investigate freely without being able to mutate data.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool

# Set by the CLI before the agent starts.
WORKSPACE: Path = Path.cwd()

MAX_ROWS = 50
MAX_LOG_BYTES = 64_000

READ_ONLY_PREFIXES = ("select", "with", "explain", "pragma")


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _error(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "is_error": True}


def _connect() -> sqlite3.Connection:
    db = WORKSPACE / "warehouse.db"
    if not db.exists():
        raise FileNotFoundError(f"No warehouse.db in workspace {WORKSPACE}")
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


@tool(
    "list_pipeline_runs",
    "List the pipeline run logs available in the workspace, newest first.",
    {},
)
async def list_pipeline_runs(args: dict[str, Any]) -> dict[str, Any]:
    logs_dir = WORKSPACE / "logs"
    if not logs_dir.is_dir():
        return _error(f"No logs/ directory in workspace {WORKSPACE}")
    logs = sorted(logs_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not logs:
        return _text("No log files found.")
    lines = [f"{p.name}  ({p.stat().st_size} bytes)" for p in logs]
    return _text("\n".join(lines))


@tool(
    "read_pipeline_log",
    "Read a pipeline run log by filename (as returned by list_pipeline_runs).",
    {"filename": str},
)
async def read_pipeline_log(args: dict[str, Any]) -> dict[str, Any]:
    logs_dir = (WORKSPACE / "logs").resolve()
    path = (logs_dir / Path(args["filename"]).name).resolve()
    if not path.is_relative_to(logs_dir) or not path.is_file():
        return _error(f"Log file not found: {args['filename']}")
    text = path.read_text(errors="replace")
    if len(text) > MAX_LOG_BYTES:
        text = text[-MAX_LOG_BYTES:]
        text = f"[truncated to last {MAX_LOG_BYTES} bytes]\n{text}"
    return _text(text)


@tool(
    "get_table_schema",
    "Get the schema (columns, types, row count) of a warehouse table. "
    "Call with no table name to list all tables.",
    {"table": str},
)
async def get_table_schema(args: dict[str, Any]) -> dict[str, Any]:
    try:
        conn = _connect()
    except FileNotFoundError as e:
        return _error(str(e))
    try:
        table = args.get("table", "").strip()
        if not table:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
            return _text("Tables:\n" + "\n".join(r["name"] for r in rows))
        cols = conn.execute(f"PRAGMA table_info({table!r})").fetchall()
        if not cols:
            return _error(f"No such table: {table}")
        count = conn.execute(f"SELECT COUNT(*) AS n FROM {table!r}").fetchone()["n"]
        lines = [f"{table} ({count} rows)"]
        lines += [f"  {c['name']}  {c['type'] or 'ANY'}{'  NOT NULL' if c['notnull'] else ''}" for c in cols]
        return _text("\n".join(lines))
    finally:
        conn.close()


@tool(
    "run_query",
    "Run a read-only SQL query (SELECT/WITH/EXPLAIN/PRAGMA) against the warehouse. "
    f"Results are capped at {MAX_ROWS} rows.",
    {"sql": str},
)
async def run_query(args: dict[str, Any]) -> dict[str, Any]:
    sql = args["sql"].strip()
    if not sql.lower().lstrip("( ").startswith(READ_ONLY_PREFIXES):
        return _error("Only read-only queries are allowed (SELECT / WITH / EXPLAIN / PRAGMA).")
    try:
        conn = _connect()
    except FileNotFoundError as e:
        return _error(str(e))
    try:
        cur = conn.execute(sql)
        rows = cur.fetchmany(MAX_ROWS + 1)
        if not rows:
            return _text("(no rows)")
        headers = rows[0].keys()
        truncated = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]
        lines = [" | ".join(headers)]
        lines += [" | ".join(str(r[h]) for h in headers) for r in rows]
        if truncated:
            lines.append(f"... (truncated at {MAX_ROWS} rows)")
        return _text("\n".join(lines))
    except sqlite3.Error as e:
        return _error(f"SQL error: {e}")
    finally:
        conn.close()


def build_server():
    """Bundle the tools into an in-process MCP server."""
    return create_sdk_mcp_server(
        name="pipeline",
        version="1.0.0",
        tools=[list_pipeline_runs, read_pipeline_log, get_table_schema, run_query],
    )


TOOL_NAMES = [
    "mcp__pipeline__list_pipeline_runs",
    "mcp__pipeline__read_pipeline_log",
    "mcp__pipeline__get_table_schema",
    "mcp__pipeline__run_query",
]
