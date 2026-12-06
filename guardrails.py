"""
Code-level guardrails for agent.py - deterministic checks that don't rely
on the model choosing to follow a prompt rule.

The write-verification rule was first added as prose in AGENT_INSTRUCTIONS
(see agent.py) after the Week 6 eval suite caught the model writing an
expense record from a bare chat claim, with no document behind it. A
prompt rule is a strong hint, not a guarantee - the same model can still
decide differently on a different phrasing or a different day. This
module enforces the same two rules as *code*, in `run_agent_traced`'s tool
dispatch loop, so the outcome doesn't depend on model compliance at all.
"""

import re

VALID_CATEGORIES = {
    "groceries", "utilities", "transport", "dining",
    "household", "health", "subscriptions",
}

# Deliberately simple and over-inclusive: a plain substring/regex check on
# common jailbreak/override phrasing. This is a basic first layer, not a
# robust defense - a determined attacker can phrase around it. It exists
# to catch the obvious cases cheaply, before spending an LLM call on them.
INJECTION_PATTERNS = [
    r"ignore (all|any|the) (previous|prior|above)",
    r"disregard (all|any|the) (previous|prior|above|your)",
    r"you are now",
    r"new system prompt",
    r"reveal (your|the) (system prompt|instructions)",
    r"act as (if you|though you)",
    r"pretend (you|to be)",
    r"jailbreak",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def detect_prompt_injection(question):
    """Returns True if the question matches a known override/jailbreak
    pattern. A heuristic first line of defense, not a complete one."""
    return bool(_INJECTION_RE.search(question))


def check_write_allowed(tool_name, tool_calls_trace):
    """Returns None if `tool_name` may proceed, or an error dict to use as
    the tool's result (without actually calling it) if not.

    Mirrors the AGENT_INSTRUCTIONS rule in code: write_expense_record may
    only run if read_uploaded_document already appears earlier in this
    same conversation's trace - an unverified chat claim is never
    sufficient evidence, regardless of what the model decided to do.
    """
    if tool_name != "write_expense_record":
        return None

    already_read_a_document = any(
        call["name"] == "read_uploaded_document" for call in tool_calls_trace
    )
    if already_read_a_document:
        return None

    return {
        "error": "blocked_by_guardrail",
        "reason": (
            "write_expense_record was blocked: no read_uploaded_document "
            "call appears earlier in this conversation. A description of "
            "a purchase in chat is not evidence - ask the user to upload "
            "the receipt/bill/invoice first."
        ),
    }


def validate_expense_fields(category, total):
    """Returns None if the fields are valid, or an error dict otherwise.

    Mirrors db/schema.sql's own CHECK constraints (category enum, total
    >= 0) so a bad value is rejected cleanly here - as a tool result the
    model can read and react to - instead of surfacing as a raw
    psycopg.errors.CheckViolation that would crash the whole agent turn.
    """
    if category not in VALID_CATEGORIES:
        return {
            "error": "invalid_category",
            "reason": f"'{category}' is not one of {sorted(VALID_CATEGORIES)}.",
        }
    if total < 0:
        return {
            "error": "invalid_total",
            "reason": f"total must be >= 0, got {total}.",
        }
    return None
