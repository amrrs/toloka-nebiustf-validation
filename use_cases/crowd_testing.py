"""Feature 3: Nebius creates test missions; Tendem runs them with real people."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from agent import ask_nebius_json, create_tendem_task, load_environment


async def run(product_url: str, audience: str, testers: int = 5) -> dict[str, Any]:
    missions = await ask_nebius_json(
        "Create behavioral usability-test missions, not leading survey questions. "
        "Return JSON only.",
        json.dumps(
            {
                "product_url": product_url,
                "audience": audience,
                "tester_count": testers,
                "required_keys": ["missions", "success_signals", "failure_taxonomy"],
            }
        ),
    )
    brief = f"""Recruit {testers} people matching: {audience}.
Ask each person to use {product_url} independently and complete these missions:
{json.dumps(missions.get("missions", []))}
Capture completion, time-on-task, wrong turns, verbatim comments, and severity.
Do not coach participants. Remove personal data from notes.
Return: one row per tester/task in results.csv and a patterns.md synthesis."""
    task = await create_tendem_task(brief)
    return {"nebius_test_design": missions, "tendem_crowd_test": task}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--audience", required=True)
    parser.add_argument("--testers", type=int, default=5)
    parser.add_argument("--env-file", default="~/Documents/nebius.env")
    parser.add_argument("--output", type=Path, default=Path("crowd-test.json"))
    args = parser.parse_args()
    load_environment(args.env_file)
    result = await run(args.url, args.audience, args.testers)
    args.output.write_text(json.dumps(result, indent=2))
    print(f"Saved {args.output}")


if __name__ == "__main__":
    asyncio.run(main())
