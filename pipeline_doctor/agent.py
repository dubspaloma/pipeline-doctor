"""The diagnosis agent: system prompt, options, and the run loop."""

from __future__ import annotations

from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

from . import tools

SYSTEM_PROMPT = """\
You are Pipeline Doctor, a data engineering diagnostician. You are pointed at a
pipeline workspace containing run logs and a read-only copy of the warehouse.

Method:
1. List the recent runs and read the failing run's log. Find the actual error,
   not just the last line — the root cause is often upstream of the final traceback.
2. Inspect the schemas of the tables involved.
3. Run targeted read-only SQL to confirm your hypothesis against real data
   (offending rows, type mismatches, nulls, duplicates, drift between source
   and target).
4. Report a diagnosis: root cause, the evidence (quote log lines and query
   results), and a concrete proposed fix — the SQL or code change you would
   make, and any backfill needed.

Do not guess. Every claim in your diagnosis must be backed by something you
read in a log or returned from a query. If the data contradicts your first
hypothesis, say so and keep digging.
"""


def build_options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={"pipeline": tools.build_server()},
        allowed_tools=tools.TOOL_NAMES,
        disallowed_tools=["Bash", "Read", "Write", "Edit", "Glob", "Grep",
                          "WebFetch", "WebSearch", "NotebookEdit"],
        max_turns=30,
    )


async def run(workspace: Path, question: str) -> None:
    tools.WORKSPACE = workspace.resolve()
    async with ClaudeSDKClient(options=build_options()) as client:
        await client.query(question)
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        print(block.text, flush=True)
                    elif isinstance(block, ToolUseBlock):
                        short = block.name.removeprefix("mcp__pipeline__")
                        arg = next(iter(block.input.values()), "")
                        print(f"  ⚙ {short} {str(arg)[:80]}", flush=True)
            elif isinstance(message, ResultMessage):
                cost = getattr(message, "total_cost_usd", None)
                if cost:
                    print(f"\n[done — ${cost:.4f}]", flush=True)
