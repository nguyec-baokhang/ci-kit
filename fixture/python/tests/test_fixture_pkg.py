"""Unit tests for fixture_pkg."""

import pytest

from fixture_pkg import greet


def test_greet_returns_expected_message() -> None:
    assert greet("ci-kit") == "hello, ci-kit"


def test_greet_rejects_blank_name() -> None:
    with pytest.raises(ValueError, match="empty"):
        greet("   ")
