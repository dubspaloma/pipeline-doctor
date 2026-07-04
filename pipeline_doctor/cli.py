"""CLI entry point.

    pipeline-doctor --demo                       # build the demo workspace and diagnose it
    pipeline-doctor -w path/to/workspace "why did last night's load fail?"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from . import agent

DEFAULT_QUESTION = "The most recent pipeline run failed. Diagnose it and propose a fix."


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="pipeline-doctor",
        description="AI agent that diagnoses failing data pipelines.",
    )
    parser.add_argument("question", nargs="?", default=DEFAULT_QUESTION,
                        help="what to investigate (default: diagnose the latest failed run)")
    parser.add_argument("-w", "--workspace", type=Path, default=Path.cwd(),
                        help="workspace directory containing logs/ and warehouse.db")
    parser.add_argument("--demo", action="store_true",
                        help="build the bundled broken-pipeline demo workspace and run against it")
    args = parser.parse_args()

    workspace = args.workspace
    if args.demo:
        from .demo import build
        workspace = build()
        print(f"Demo workspace ready at {workspace}\n", flush=True)

    if not (workspace / "logs").is_dir():
        sys.exit(f"error: {workspace} does not look like a workspace (no logs/ directory). "
                 "Try --demo, or point -w at a directory with logs/ and warehouse.db.")

    asyncio.run(agent.run(workspace, args.question))


if __name__ == "__main__":
    main()
