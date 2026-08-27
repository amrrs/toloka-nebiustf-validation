"""Shared Nebius Token Factory + Tendem agent loop used by every recipe."""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import AsyncExitStack
from typing import Any

from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from openai import OpenAI

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
TENDEM_MCP_URL = "https://mcp.tendem.ai/mcp"
DEFAULT_MODEL = "openai/gpt-oss-120b"

# A task may be prepared and quoted, but spending remains a human decision.
SAFE_TO_AUTO_RUN = {
    "get_account",
    "list_tasks",
    "get_task",
    "read_chat",
    "get_task_result",
    "create_task",
    "send_message",
}

SYSTEM_PROMPT = """You are an enterprise agent running on Nebius Token Factory.
Do planning, analysis, drafting, and synthesis yourself. Call Tendem only for work that genuinely
needs a vetted human: verification, expert judgment, manual research, inaccessible sources, or
subjective quality review. Minimize the data sent to Tendem and never send credentials or secrets.
Tendem tasks are asynchronous. You may create and scope a task, but never approve paid execution.
If approval is needed, return the task ID and quote for a person to review."""


def load_environment(env_file: str | None = None) -> None:
    """Load separate Nebius and Tendem credentials, then the project .env."""
    nebius_file = os.path.expanduser(
        env_file or os.getenv("NEBIUS_ENV_FILE", "~/Documents/nebius.env")
    )
    tendem_file = os.path.expanduser(
        os.getenv("TENDEM_ENV_FILE", "~/Documents/tandem.env")
    )
    load_dotenv(nebius_file, override=False)
    load_dotenv(tendem_file, override=False)
    load_dotenv(override=False)


def is_tool_allowed(tool_name: str) -> bool:
    """Approval, cancellation, and unknown tools fail closed."""
    return tool_name in SAFE_TO_AUTO_RUN


def mcp_tools_to_openai(tools: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description or "Tendem MCP tool",
                "parameters": tool.inputSchema,
            },
        }
        for tool in tools
    ]


def tool_result_text(result: Any) -> str:
    if result.isError:
        return json.dumps({"error": True, "content": str(result.content)})
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return json.dumps(structured, default=str)
    return "\n".join(block.text for block in result.content if getattr(block, "text", None))


def nebius_client() -> OpenAI:
    """Create the shared OpenAI-compatible Nebius client."""
    return OpenAI(
        base_url=os.getenv("NEBIUS_BASE_URL", NEBIUS_BASE_URL),
        api_key=os.environ["NEBIUS_API_KEY"],
    )


async def ask_nebius_json(system: str, prompt: str) -> dict[str, Any]:
    """Ask Nebius for a machine-readable object and reject malformed output."""
    response = await asyncio.to_thread(
        nebius_client().chat.completions.create,
        model=os.getenv("NEBIUS_MODEL", DEFAULT_MODEL),
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0.1,
        max_tokens=2_500,
    )
    content = response.choices[0].message.content or "{}"
    result = json.loads(content)
    if not isinstance(result, dict):
        raise ValueError("Nebius returned JSON that was not an object")
    return result


async def call_tendem(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Call one safe Tendem MCP tool directly and return its structured result."""
    if not is_tool_allowed(tool_name):
        raise PermissionError(f"Tendem tool requires explicit human action: {tool_name}")
    async with streamablehttp_client(
        os.getenv("TENDEM_MCP_URL", TENDEM_MCP_URL),
        headers={"Authorization": f"ApiKey {os.environ['TENDEM_API_KEY']}"},
    ) as streams:
        read, write, _ = streams
        async with ClientSession(read, write) as session:
            await session.initialize()
            available = {tool.name for tool in (await session.list_tools()).tools}
            if tool_name not in available:
                raise ValueError(f"Tendem MCP does not expose {tool_name}")
            result = await session.call_tool(tool_name, arguments)
            text = tool_result_text(result)
            try:
                parsed = json.loads(text)
                return parsed if isinstance(parsed, dict) else {"result": parsed}
            except json.JSONDecodeError:
                return {"result": text}


async def create_tendem_task(brief: str) -> dict[str, Any]:
    """Submit a scoped human task; approval remains a separate human action."""
    return await call_tendem("create_task", {"description": brief})


async def run_agent(prompt: str, *, use_tendem: bool) -> str:
    """Run one recipe through Nebius, optionally exposing Tendem MCP tools."""
    client = nebius_client()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    async with AsyncExitStack() as stack:
        session: ClientSession | None = None
        openai_tools: list[dict[str, Any]] = []

        if use_tendem:
            streams = await stack.enter_async_context(
                streamablehttp_client(
                    os.getenv("TENDEM_MCP_URL", TENDEM_MCP_URL),
                    headers={"Authorization": f"ApiKey {os.environ['TENDEM_API_KEY']}"},
                )
            )
            read, write, _ = streams
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            openai_tools = mcp_tools_to_openai((await session.list_tools()).tools)

        for _ in range(8):
            request: dict[str, Any] = {
                "model": os.getenv("NEBIUS_MODEL", DEFAULT_MODEL),
                "messages": messages,
                "temperature": 0.1,
                "max_tokens": 1_200,
            }
            if openai_tools:
                request.update({"tools": openai_tools, "tool_choice": "auto"})

            response = await asyncio.to_thread(client.chat.completions.create, **request)
            reply = response.choices[0].message
            messages.append(reply.model_dump(exclude_none=True))

            if not reply.tool_calls:
                return reply.content or ""

            for call in reply.tool_calls:
                name = call.function.name
                arguments = json.loads(call.function.arguments or "{}")
                if not is_tool_allowed(name):
                    output = json.dumps(
                        {
                            "blocked": True,
                            "reason": f"{name} requires explicit human action",
                        }
                    )
                else:
                    assert session is not None
                    output = tool_result_text(await session.call_tool(name, arguments))
                messages.append({"role": "tool", "tool_call_id": call.id, "content": output})

    raise RuntimeError("The agent reached its step limit")
