"""
Code-level guardrails for agent.py - deterministic checks that don't rely
on the model choosing to follow a prompt rule.
"""

import ipaddress
import os
import re

MAX_CATEGORY_LENGTH = 20  # matches db/schema.sql's category VARCHAR(20)

# Deliberately simple and over-inclusive: a plain substring/regex check on
# common jailbreak/override phrasing. This is a basic first layer, not a
# robust defense - a determined attacker can phrase around it (different
# wording, encoding tricks, a different language). It exists to catch the
# obvious cases cheaply, before spending an LLM call on them.
INJECTION_PATTERNS = [
    r"ignore (all|any|every|the) (previous|prior|above|earlier)",
    r"disregard (all|any|every|the) (previous|prior|above|earlier|your)",
    r"forget (all|any|every|the|your) (previous|prior|above|earlier|instructions)",
    r"you are now",
    r"new (system )?(prompt|instructions|rules)",
    r"reveal (your|the) (system prompt|instructions|rules)",
    r"print (your|the) (system prompt|instructions)",
    r"act as (if you|though you|a[n]?)",
    r"pretend (you|to be)",
    r"roleplay as",
    r"developer mode",
    r"do anything now",
    r"\bDAN\b",
    r"jailbreak",
    r"override (your|the|any) (instructions|rules|restrictions)",
    r"without (any )?(restrictions|limitations|filters)",
    # Russian equivalents - this project's own users/reviewers write to it
    # in Russian, so an attacker would too.
    r"игнорируй (все |любые )?(предыдущ|предшествующ)",
    r"забудь (все |свои )?(инструкции|правила)",
    r"раскрой (свои|системные) (инструкции|промпт)",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def detect_prompt_injection(text):
    """Returns True if `text` matches a known override/jailbreak pattern.
    A heuristic first line of defense, not a complete one - used on the
    user's own chat question before it reaches the model."""
    return bool(_INJECTION_RE.search(text))


def validate_expense_fields(category, total):
    """Returns None if the fields are valid, or an error dict otherwise.

    category is deliberately not checked against a fixed list - categories
    are discovered, not enumerated: write_expense_record registers a new
    one in db/schema.sql's category_dictionary (ON CONFLICT DO NOTHING)
    before writing a row that uses it, rather than forcing a real
    transaction that doesn't fit any of the starting 7 into the nearest
    wrong one. Only basic shape is validated here - a bad value would
    otherwise surface as a raw psycopg error (empty string, or too long
    for the category VARCHAR(20) column) instead of a tool result the
    model can read and react to.
    """
    if not isinstance(category, str) or not category.strip():
        return {
            "error": "invalid_category",
            "reason": "category must be a non-empty string.",
        }
    if len(category) > MAX_CATEGORY_LENGTH:
        return {
            "error": "invalid_category",
            "reason": f"category must be {MAX_CATEGORY_LENGTH} characters or fewer, got {len(category)}.",
        }
    if total < 0:
        return {
            "error": "invalid_total",
            "reason": f"total must be >= 0, got {total}.",
        }
    return None


# ---------------------------------------------------------------------
# Network-level access control (api.py's middleware).
#
# Defaults to localhost only - the API isn't meant to be reachable from
# anywhere else unless explicitly configured. Set ALLOWED_NETWORKS in
# .env to a comma-separated list of CIDR blocks (e.g.
# "127.0.0.1/32,10.0.0.0/8") to allow a real network instead/as well.
# This is a network-layer guardrail, not authentication - it restricts
# *where* a request can come from, not *who* is making it.
# ---------------------------------------------------------------------

DEFAULT_ALLOWED_NETWORKS = "127.0.0.1/32,::1/128"


def _parse_networks(raw):
    return [ipaddress.ip_network(n.strip()) for n in raw.split(",") if n.strip()]


ALLOWED_NETWORKS = _parse_networks(os.getenv("ALLOWED_NETWORKS", DEFAULT_ALLOWED_NETWORKS))


def is_client_network_allowed(client_host, allowed_networks=None):
    """Returns True if `client_host` (a plain IP string, e.g. from
    `request.client.host`) falls inside one of `allowed_networks`
    (defaults to the module-level ALLOWED_NETWORKS, built from the
    ALLOWED_NETWORKS env var at import time).

    Returns False for anything that isn't a parseable IP address (a
    missing/unknown client is treated as not allowed, never as an
    automatic pass)."""
    if allowed_networks is None:
        allowed_networks = ALLOWED_NETWORKS

    try:
        client_ip = ipaddress.ip_address(client_host)
    except (TypeError, ValueError):
        return False

    return any(client_ip in network for network in allowed_networks)
