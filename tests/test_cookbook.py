from agent import SAFE_TO_AUTO_RUN, is_tool_allowed
from use_cases.invoice_vision_human_validation import Invoice, parse_json, requires_human_validation


def test_paid_approval_is_never_automatic() -> None:
    assert "approve_task" not in SAFE_TO_AUTO_RUN
    assert not is_tool_allowed("approve_task")


def test_unknown_tools_fail_closed() -> None:
    assert not is_tool_allowed("unknown_admin_tool")


def test_all_four_tendem_features_have_independent_implementations() -> None:
    from use_cases import (
        crowd_testing,
        expert_review,
        hybrid_synthetic_data,
        phone_research,
        verified_research,
    )

    modules = [
        verified_research,
        expert_review,
        crowd_testing,
        phone_research,
        hybrid_synthetic_data,
    ]
    assert all(callable(module.run) for module in modules)
    assert len({module.__name__ for module in modules}) == 5


def test_invoice_gate_escalates_uncertain_or_incomplete_vision_results() -> None:
    complete = Invoice("a.png", "INV-1", "2026-08-19", "Northstar", 10.0, "USD", 0.99, "nebius")
    assert not requires_human_validation(complete)
    uncertain = Invoice("a.png", "INV-1", "2026-08-19", "Northstar", 10.0, "USD", 0.5, "nebius")
    assert requires_human_validation(uncertain)
    assert parse_json('```json\n{"invoice_number":"INV-1"}\n```')["invoice_number"] == "INV-1"
