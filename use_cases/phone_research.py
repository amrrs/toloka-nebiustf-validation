"""Nebius designs a neutral interview; Tendem humans conduct the calls.

Edit the CONFIGURATION section, then run:
    uv run python use_cases/phone_research.py
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from agent import ask_nebius_json, create_tendem_task, load_environment

# ---------------------------- CONFIGURATION ----------------------------
CONTACTS_FILE = Path("examples/phone_contacts.example.json")
RESEARCH_GOAL = "Understand why teams abandon an AI trial before activation"
OUTPUT_FILE = Path("documents/phone-research.json")
NEBIUS_ENV_FILE = "~/Documents/nebius.env"
TENDEM_ENV_FILE = "~/Documents/tandem.env"
# ----------------------------------------------------------------------


async def run(contacts_file: Path, research_goal: str) -> dict[str, Any]:
    contacts = json.loads(contacts_file.read_text())
    script = await ask_nebius_json(
        "Create a neutral customer-discovery phone script. Avoid leading questions. "
        "Return JSON only.",
        json.dumps(
            {
                "research_goal": research_goal,
                "contact_count": len(contacts),
                "required_keys": ["opening", "consent_language", "questions", "coding_scheme"],
            }
        ),
    )
    brief = f"""Conduct customer-discovery phone calls with the supplied contacts.
Goal: {research_goal}
Use this neutral script: {json.dumps(script)}
Confirm identity and recording/note-taking consent before questions.
Make at most 2 attempts per contact during local business hours.
Never sell or promise anything. Record disposition, anonymized notes, and exact quotes with consent.
Return: calls.csv and insights.md. Contacts: {json.dumps(contacts)}"""
    task = await create_tendem_task(brief)
    return {"nebius_interview_design": script, "tendem_phone_task": task}


async def main() -> None:
    os.environ.setdefault("TENDEM_ENV_FILE", TENDEM_ENV_FILE)
    load_environment(NEBIUS_ENV_FILE)
    result = await run(CONTACTS_FILE, RESEARCH_GOAL)
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(json.dumps(result, indent=2))
    print(f"Saved {OUTPUT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
