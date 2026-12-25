"""Minimal fixture package exercised by reusable-python-ci.yml."""


def greet(name: str) -> str:
    """Return a deterministic greeting."""
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("name must not be empty")
    return f"hello, {cleaned}"
