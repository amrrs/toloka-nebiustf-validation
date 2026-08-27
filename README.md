# Nebius Token Factory + Tendem: Human as a Tool

This cookbook teaches one practical pattern:

> Let Nebius Token Factory do the fast AI work, and call a Tendem human expert only when the task
> needs verification, judgment, or manual research.

The result is stronger than either side alone. Nebius plans, analyzes, and synthesizes quickly;
Tendem handles the small part where an enterprise should not trust a plausible guess.

## The flow

```text
User request
    ↓
Nebius Token Factory: plan, analyze, draft
    ↓ only when human work is needed
Tendem MCP: human verification or expert review
    ↓
Nebius Token Factory: combine the result into the final artifact
```

Each use case has its own runnable recipe. A small [agent.py](agent.py) helper contains only the
shared Nebius + MCP loop:

```text
agent.py
use_cases/
  verified_research.py
  expert_review.py
  crowd_testing.py
  phone_research.py
  hybrid_synthetic_data.py
```

## Four Tendem capabilities, amplified by Nebius

### 1. Verified competitive research

Nebius designs the research plan and schema. Tendem researchers verify current facts against primary
sources and return a QA'd CSV plus findings memo.

```bash
uv run python -m use_cases.verified_research
```

### 2. Independent expert review

Nebius reads a technical specification and forms risk hypotheses. Tendem matches a vetted domain
specialist who challenges the analysis and returns concrete remediation.

```bash
uv run python -m use_cases.expert_review
```

### 3. Crowd usability testing

Nebius designs behavioral missions and success signals. Tendem recruits target users, runs sessions,
and returns observed behavior rather than synthetic persona feedback.

```bash
uv run python -m use_cases.crowd_testing
```

### 4. Human phone research

Nebius writes a neutral interview script and coding scheme. Tendem humans conduct calls, handle
natural follow-ups, and return consented, anonymized evidence.

```bash
uv run python -m use_cases.phone_research
```

## Setup

Install the small set of dependencies:

```bash
uv sync --extra dev
```

Load the Nebius key already available on this machine:

```bash
set -a
source ~/Documents/nebius.env
set +a
```

The commands above run the Nebius planning stage only. To let the agent call Tendem, generate an API
key in **Tendem → Account Settings → Tendem MCP → Agent Builders**, then run:

```bash
export TENDEM_API_KEY="..."

uv run python -m use_cases.verified_research
```

## What the code teaches

The shared implementation has four short ideas:

1. Create an OpenAI-compatible client pointed at Nebius Token Factory.
2. Connect to `https://mcp.tendem.ai/mcp` and discover its tools.
3. Give the discovered tool schemas to the Nebius model.
4. Execute the selected Tendem tool and return the result to Nebius.

The safety rule is visible in one set:

```python
SAFE_TO_AUTO_RUN = {
    "get_account",
    "list_tasks",
    "get_task",
    "read_chat",
    "get_task_result",
    "create_task",
    "send_message",
}
```

`approve_task` is deliberately absent. The agent may prepare and scope a human task, but a person
must review the quote before paid execution begins. Unknown tools are blocked too.

## Why this is enterprise-ready without being complicated

- Human work is used selectively, keeping cost and latency under control.
- Paid execution is separated from planning and task creation.
- Claims can carry provenance, dates, confidence, and human-verification status.
- Unknown tool actions fail closed.
- Credentials stay in environment variables.
- The use cases preserve final ownership with the appropriate enterprise decision-maker.

For a production service, teams can later add their preferred audit log, RBAC, budget controls, and
workflow engine. Those are deployment choices, so they are intentionally outside this teaching
cookbook.

## Test

```bash
uv run pytest -q
```

The tests check the most important invariant: paid Tendem approval is never automatic.

## References

- [Nebius Token Factory quickstart](https://docs.tokenfactory.nebius.com/quickstart)
- [Nebius function calling](https://docs.tokenfactory.nebius.com/ai-models-inference/function-calling)
- [Tendem MCP for agent builders](https://tendem.ai/blog/tendem-mcp-for-agent-builders)
- [Tendem MCP connection guide](https://tendem.ai/for/mcp)
