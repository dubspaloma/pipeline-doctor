# Pipeline Doctor 🩺

An AI agent that diagnoses failing data pipelines. Point it at a workspace with
run logs and a warehouse, and it investigates the way a data engineer would:
read the failing log, inspect the schemas, run targeted SQL against real data,
and report a root cause with evidence and a proposed fix.

Built on the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/python)
with custom tools exposed over an in-process MCP server.

```
$ pipeline-doctor --demo

  ⚙ list_pipeline_runs
  ⚙ read_pipeline_log orders_nightly_2026-07-03.log
  ⚙ get_table_schema orders
  ⚙ run_query SELECT unit_price, COUNT(*) FROM raw_orders WHERE CAST(unit_price AS REAL)...

Root cause: upstream schema drift in the vendor feed. On 2026-07-02 the feed
grew a 14th column (discount_pct) and began sending unit_price='N/A' for
comped orders. CAST('N/A' AS REAL) yields 0.0, which violates the
CHECK (unit_price > 0) constraint on orders — the load died after 3,187 rows...
```

## How it works

```
CLI ──► ClaudeSDKClient (agent loop)
              │
              ▼ tool calls (MCP, in-process)
        ┌───────────────────────────────┐
        │ list_pipeline_runs            │  logs/*.log
        │ read_pipeline_log             │
        │ get_table_schema              │  warehouse.db (opened read-only)
        │ run_query  (SELECT-only)      │
        └───────────────────────────────┘
```

Design choices worth noting:

- **Read-only by construction.** The SQLite connection is opened `mode=ro` and
  `run_query` rejects non-SELECT statements — the agent can investigate freely
  but cannot mutate the warehouse. Tools are the security boundary, not the prompt.
- **Custom tools over bash.** Each action is a typed tool the harness can
  gate, log, and cap (row limits, log truncation, path-traversal checks).
- **Evidence-required prompting.** The system prompt requires every claim in
  the diagnosis to be backed by a quoted log line or query result.

## Install & run

```bash
pip install -e .
export ANTHROPIC_API_KEY=sk-ant-...   # or authenticate via `claude` / `ant auth login`

# Bundled demo: a broken nightly orders load with planted schema drift
pipeline-doctor --demo

# Your own pipeline
pipeline-doctor -w /path/to/workspace "why did last night's orders load fail?"
```

A workspace is any directory with `logs/*.log` and a `warehouse.db` SQLite
file. Adapting the tools to Postgres/BigQuery/Snowflake is a matter of
swapping the connection in `pipeline_doctor/tools.py`.

## The demo scenario

`--demo` builds a workspace where the nightly `orders` load failed:
an upstream vendor feed silently added a `discount_pct` column and started
sending `unit_price='N/A'` for comped orders. The final traceback blames a
CHECK constraint on the insert — the actual root cause is two steps upstream.
The agent has to correlate the log's column-count warning with the raw data
to find it. No hints are in the prompt; it earns the diagnosis from the tools.

## License

MIT
