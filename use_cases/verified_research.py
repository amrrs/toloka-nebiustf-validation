"""Feature 1: Nebius plans research; Tendem humans verify current facts."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from agent import ask_nebius_json, create_tendem_task, load_environment


async def run(company: str, market: str, region: str) -> dict[str, Any]:
    plan = await ask_nebius_json(
        "Design a focused competitive-research plan. Return JSON only.",
        json.dumps(
            {
                "company": company,
                "market": market,
                "region": region,
                "required_keys": ["competitors", "questions", "comparison_columns"],
            }
        ),
    )
    brief = f"""Research {market} in {region} for {company}.
Verify up to 8 competitors selected from: {plan.get("competitors", [])}.
For each competitor collect pricing, packaging, target customer, and two customer proofs.
Use primary sources. Every fact must include source URL and observation date.
Return: competitor.csv plus a short markdown findings memo.
Do not infer missing facts; mark them not verified."""
    task = await create_tendem_task(brief)
    return {"nebius_research_plan": plan, "tendem_task": task}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--company", required=True)
    parser.add_argument("--market", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--env-file", default="~/Documents/nebius.env")
    parser.add_argument("--output", type=Path, default=Path("verified-research.json"))
    args = parser.parse_args()
    load_environment(args.env_file)
    result = await run(args.company, args.market, args.region)
    args.output.write_text(json.dumps(result, indent=2))
    print(f"Saved {args.output}")


if __name__ == "__main__":
    asyncio.run(main())
