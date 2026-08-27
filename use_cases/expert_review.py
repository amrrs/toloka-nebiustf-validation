"""Feature 2: Nebius drafts architecture; a Tendem specialist challenges it."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from agent import ask_nebius_json, create_tendem_task, load_environment


async def run(spec_file: Path, domain: str) -> dict[str, Any]:
    spec = spec_file.read_text()
    draft_review = await ask_nebius_json(
        "Act as a principal engineer. Find risks and unanswered questions. Return JSON only.",
        json.dumps(
            {
                "domain": domain,
                "specification": spec,
                "required_keys": ["architecture_summary", "risk_hypotheses", "review_questions"],
            }
        ),
    )
    brief = f"""Act as an independent senior {domain} specialist.
Review the attached specification below and challenge Nebius's risk hypotheses.
For each finding provide severity, evidence, failure scenario, and concrete remediation.
Explicitly disagree with weak AI findings and identify issues the AI missed.
Return: reviewed-spec.md and a go/no-go recommendation.

SPECIFICATION:
{spec}

NEBIUS HYPOTHESES:
{json.dumps(draft_review.get("risk_hypotheses", []))}"""
    task = await create_tendem_task(brief)
    return {"nebius_pre_review": draft_review, "tendem_expert_task": task}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--env-file", default="~/Documents/nebius.env")
    parser.add_argument("--output", type=Path, default=Path("expert-review.json"))
    args = parser.parse_args()
    load_environment(args.env_file)
    result = await run(args.spec, args.domain)
    args.output.write_text(json.dumps(result, indent=2))
    print(f"Saved {args.output}")


if __name__ == "__main__":
    asyncio.run(main())
