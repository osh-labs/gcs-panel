"""Fixtures for both test trees. Nothing here may import Qt."""

from __future__ import annotations

import pytest

from gcspanel.clock import FakeClock


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()
