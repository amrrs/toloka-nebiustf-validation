"""Nebius vision invoice extraction with selective Tendem human validation.

Edit the CONFIGURATION section, then run:
    uv run python use_cases/invoice_vision_human_validation.py
"""

import asyncio
import base64
import csv
import json
import mimetypes
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx
from langchain_tendem import Tendem, advance_task, prepare_task

from agent import ask_nebius_json, load_environment, nebius_client

# ---------------------------- CONFIGURATION ----------------------------
# This is the only section most users need to edit. The program intentionally
# uses plain Python constants instead of command-line arguments or a framework.
INBOX = Path("documents/inbox")
OUTPUT_CSV = Path("documents/extracted.csv")
TASK_JOURNAL = Path("documents/tendem-tasks.json")
NEBIUS_ENV_FILE = "~/Documents/nebius.env"
TENDEM_ENV_FILE = "~/Documents/tandem.env"
VISION_MODEL = "Qwen/Qwen2.5-VL-72B-Instruct"
MIN_CONFIDENCE = 0.95
MAX_HUMAN_PRICE_USD = 10.0  # Quotes at or below this cap are approved by the package.
HUMAN_WAIT_SECONDS = 6 * 60 * 60
SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
# ----------------------------------------------------------------------

# Nebius and the human validator must return the same fields. Keeping this list
# in one place prevents the two sides of the workflow from drifting apart.
FIELDS = ["invoice_number", "issue_date", "vendor_name", "total_amount", "currency"]


@dataclass
class Invoice:
    """One normalized invoice record, regardless of who finalized it."""

    file: str
    invoice_number: str | None
    issue_date: str | None
    vendor_name: str | None
    total_amount: float | None
    currency: str | None
    confidence: float
    source: str
    notes: str = ""


def image_data_url(path: Path) -> str:
    """Encode a local image in the format accepted by the vision API."""

    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode()
    return f"data:{mime};base64,{encoded}"


def parse_json(text: str) -> dict[str, Any]:
    """Extract one JSON object from either plain or fenced model output."""

    # Models sometimes wrap otherwise-valid JSON in a Markdown code fence.
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else text[text.find("{") : text.rfind("}") + 1]
    result = json.loads(candidate)
    if not isinstance(result, dict):
        raise ValueError("Expected one JSON object")
    return result


async def extract_with_nebius(path: Path) -> Invoice:
    """Use Nebius vision to produce the scalable first-pass extraction."""

    prompt = """Read this invoice image and return ONLY one JSON object with:
invoice_number, issue_date (YYYY-MM-DD or null), vendor_name, total_amount (number or null),
currency (three-letter code or null), confidence (0 to 1), and notes.
Confidence must reflect readability and certainty across every required field.
Never guess obscured text."""
    # The generated Nebius client is synchronous. Running it in a worker thread
    # keeps this async workflow responsive while the network request is active.
    response = await asyncio.to_thread(
        nebius_client().chat.completions.create,
        model=os.getenv("NEBIUS_VISION_MODEL", VISION_MODEL),
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_data_url(path)}},
                ],
            }
        ],
        temperature=0,
        max_tokens=700,
    )
    # Normalize the model output immediately. Downstream code works with a
    # typed Invoice object instead of passing loosely structured JSON around.
    data = parse_json(response.choices[0].message.content or "{}")
    return Invoice(
        file=path.name,
        invoice_number=data.get("invoice_number"),
        issue_date=data.get("issue_date"),
        vendor_name=data.get("vendor_name"),
        total_amount=data.get("total_amount"),
        currency=data.get("currency"),
        confidence=float(data.get("confidence", 0)),
        source="nebius-vision",
        notes=str(data.get("notes", "")),
    )


def requires_human_validation(invoice: Invoice) -> bool:
    """Apply the reviewed policy that selects invoices for extra validation.

    This decision is deliberately normal Python—not another model call—so it
    is deterministic, auditable, and straightforward to unit test.
    """

    values = [
        invoice.invoice_number,
        invoice.issue_date,
        invoice.vendor_name,
        invoice.total_amount,
        invoice.currency,
    ]
    return invoice.confidence < MIN_CONFIDENCE or any(value in (None, "") for value in values)


def read_journal() -> dict[str, str]:
    """Load invoice-file-to-Tendem-task mappings from an earlier run."""

    if not TASK_JOURNAL.exists():
        return {}
    return json.loads(TASK_JOURNAL.read_text())


def write_journal(journal: dict[str, str]) -> None:
    """Persist active task IDs so a restart does not buy duplicate work."""

    TASK_JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    TASK_JOURNAL.write_text(json.dumps(journal, indent=2))


async def ensure_tendem_file_visible(tendem: Tendem, task_id: str, path: Path) -> None:
    """Upload to the decoded Azure folder path that Tendem's worker validates.

    The current upload URL encodes the slash between the task ID and
    ``customer-files``. Decoding only the URL path makes the same uploaded blob
    visible to the human-task worker. This compatibility step can be removed
    once the upstream client emits the decoded path itself.
    """
    info = await tendem.get_file_upload_url(task_id)
    upload_url = str(info["upload_url"])
    parts = urlsplit(upload_url)
    host = parts.netloc.replace(".dfs.core.windows.net", ".blob.core.windows.net")
    blob_path = f"{unquote(parts.path).rstrip('/')}/{path.name}"
    blob_url = urlunsplit((parts.scheme, host, blob_path, parts.query, parts.fragment))
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.put(
            blob_url,
            content=path.read_bytes(),
            headers={"x-ms-blob-type": "BlockBlob"},
        )
        response.raise_for_status()

    chat = await tendem.read_chat(task_id)
    offset = int(chat.get("last_seen_offset", 0))
    await tendem.send_message(
        task_id,
        f"Use the uploaded task file customer-files/{path.name} and continue with estimation.",
        last_seen_offset=offset,
    )


async def outcome_json(outcome: Any) -> dict[str, Any]:
    """Read JSON returned inline or as a Tendem deliverable file."""
    content = outcome.content or ""
    if "{" in content:
        return parse_json(content)
    for deliverable in outcome.files:
        if deliverable.url and (deliverable.name or "").lower().endswith(".json"):
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(deliverable.url)
                response.raise_for_status()
            data = response.json()
            if isinstance(data, dict):
                return data
    raise ValueError("Tendem returned neither inline JSON nor a JSON deliverable")


async def validate_with_human(path: Path, draft: Invoice, tendem: Tendem) -> Invoice:
    """Obtain additional human validation and return the normalized result."""

    journal = read_journal()
    # Reuse an existing task after a restart; create one only for a new image.
    task_id = journal.get(path.name)
    brief = f"""Read the attached invoice image and return ONLY valid JSON with these keys:
{", ".join(FIELDS)} and notes. Use null for unreadable values. total_amount must be a number.
issue_date must be YYYY-MM-DD. currency must be a three-letter code.
Nebius produced this uncertain draft; verify every field independently:
{json.dumps(asdict(draft))}"""
    if not task_id:
        task_id = await prepare_task(
            tendem,
            brief,
            name=f"Verify invoice {path.name}",
            files=[path],
        )
        await ensure_tendem_file_visible(tendem, task_id, path)
        journal[path.name] = task_id
        write_journal(journal)

    reply: str | None = None
    while True:
        # advance_task moves the job through scoping, estimation, approval,
        # execution, and result delivery. It never approves above our cap.
        event = await advance_task(
            tendem,
            task_id,
            max_price=MAX_HUMAN_PRICE_USD,
            timeout=HUMAN_WAIT_SECONDS,
            reply=reply,
        )
        reply = None
        if event.kind == "question":
            # A Tendem worker may ask a scoping question before quoting. Nebius
            # may answer only from the original brief; it cannot expand scope.
            answer = await ask_nebius_json(
                "Answer the human task-scoping question using only the supplied brief. "
                "Return JSON.",
                json.dumps({"brief": brief, "question": event.text, "required_key": "answer"}),
            )
            reply = str(answer.get("answer", "Please follow the brief exactly."))
            continue
        if event.kind == "over_budget":
            # Fail closed: a person must review policy before spending more.
            raise RuntimeError(f"Human quote {event.price} exceeds ${MAX_HUMAN_PRICE_USD:.2f}")
        if event.kind == "pending":
            continue
        if event.kind != "result" or event.outcome is None:
            raise RuntimeError(f"Unexpected Tendem event: {event.kind}")
        # Tendem may return JSON directly or attach it as a deliverable. The
        # helper hides that transport difference from the business workflow.
        data = await outcome_json(event.outcome)
        # The paid task is complete, so it no longer needs to be resumed.
        journal.pop(path.name, None)
        write_journal(journal)
        return Invoice(
            file=path.name,
            invoice_number=data.get("invoice_number"),
            issue_date=data.get("issue_date"),
            vendor_name=data.get("vendor_name"),
            total_amount=data.get("total_amount"),
            currency=data.get("currency"),
            confidence=1.0,
            source="tendem-human",
            notes=str(data.get("notes", "Human verified")),
        )


def write_csv(rows: list[Invoice]) -> None:
    """Write the current finalized records with model/human provenance."""

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_CSV.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(Invoice.__annotations__))
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)


async def main() -> None:
    """Process every supported image and persist each completed invoice."""

    # agent.py loads the Tendem file named by TENDEM_ENV_FILE alongside the
    # explicit Nebius environment file passed here.
    os.environ.setdefault("TENDEM_ENV_FILE", TENDEM_ENV_FILE)
    load_environment(NEBIUS_ENV_FILE)

    # Sorting makes processing and resulting CSV order repeatable across runs.
    paths = sorted(path for path in INBOX.iterdir() if path.suffix.lower() in SUPPORTED_SUFFIXES)
    if not paths:
        raise SystemExit(f"Put invoice images in {INBOX.resolve()}")
    tendem = Tendem(api_key=os.getenv("TENDEM_API_KEY"), max_price=MAX_HUMAN_PRICE_USD)
    rows: list[Invoice] = []
    for path in paths:
        # Every document starts with Nebius. Tendem is used only when the
        # deterministic policy requests an additional validation step.
        invoice = await extract_with_nebius(path)
        if requires_human_validation(invoice):
            invoice = await validate_with_human(path, invoice, tendem)
        rows.append(invoice)
        # Save after each invoice so completed work survives a later interruption
        # while another document is waiting for a human response.
        write_csv(rows)
        print(f"{path.name}: {invoice.source} ({invoice.confidence:.2f})")
    print(f"Saved {len(rows)} invoices to {OUTPUT_CSV}")


if __name__ == "__main__":
    asyncio.run(main())
