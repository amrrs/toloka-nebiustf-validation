"""Generate schema-constrained synthetic data with expert validation via Tendem/Toloka."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from agent import ask_nebius_json, create_tendem_task, load_environment


def validate(records: list[dict[str, Any]], required_fields: list[str]) -> dict[str, Any]:
    missing = [
        {
            "index": index,
            "fields": [field for field in required_fields if record.get(field) is None],
        }
        for index, record in enumerate(records)
        if any(record.get(field) is None for field in required_fields)
    ]
    serialized = [json.dumps(record, sort_keys=True) for record in records]
    return {
        "record_count": len(records),
        "duplicate_count": len(serialized) - len(set(serialized)),
        "missing_required": missing,
        "valid": not missing and len(serialized) == len(set(serialized)),
    }


async def run(domain: str, use_case: str, records: int) -> dict[str, Any]:
    design = await ask_nebius_json(
        "You are a data architect. Design a privacy-safe synthetic dataset. Return JSON only.",
        json.dumps(
            {
                "domain": domain,
                "use_case": use_case,
                "target_records": records,
                "required_keys": ["taxonomy", "schema", "required_fields", "coverage_slices"],
            }
        ),
    )
    generated = await ask_nebius_json(
        "Generate fictional data only. Never reproduce real people, companies, or secrets. "
        "Return JSON.",
        json.dumps(
            {
                "schema": design.get("schema", {}),
                "coverage_slices": design.get("coverage_slices", []),
                "record_count": records,
                "required_output": {"records": "array of objects"},
            }
        ),
    )
    rows = generated.get("records", [])
    required = design.get("required_fields", [])
    checks = validate(rows, required)
    review_sample = rows[: min(50, len(rows))]
    brief = f"""Validate this synthetic {domain} dataset for the use case: {use_case}.
Review the attached sample for realism, internal consistency, domain correctness,
coverage of rare cases, privacy leakage, and compliance with the supplied schema.
For every row choose accept, repair, or reject and explain failures using a reusable reason code.
Return reviewed-sample.jsonl, rubric.md, and a distribution/coverage assessment.

DATASET DESIGN:
{json.dumps(design)}

SAMPLE:
{json.dumps(review_sample)}"""
    task = await create_tendem_task(brief)
    return {
        "dataset_design": design,
        "records": rows,
        "automated_validation": checks,
        "tendem_expert_validation_task": task,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--use-case", required=True)
    parser.add_argument("--records", type=int, default=25)
    parser.add_argument("--env-file", default="~/Documents/nebius.env")
    parser.add_argument("--output", type=Path, default=Path("hybrid-synthetic-data.json"))
    args = parser.parse_args()
    if not 1 <= args.records <= 200:
        parser.error("--records must be between 1 and 200 for this cookbook")
    load_environment(args.env_file)
    result = await run(args.domain, args.use_case, args.records)
    args.output.write_text(json.dumps(result, indent=2))
    print(f"Saved {args.output}")


if __name__ == "__main__":
    asyncio.run(main())
