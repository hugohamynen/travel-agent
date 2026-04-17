"""Shared pytest fixtures. Loads synthetic HTML samples from tests/fixtures/."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def search_html_minimal(fixtures_dir: Path) -> str:
    return (fixtures_dir / "search_minimal.html").read_text()


@pytest.fixture
def search_html_empty(fixtures_dir: Path) -> str:
    return (fixtures_dir / "search_empty.html").read_text()


@pytest.fixture
def listing_html_sample(fixtures_dir: Path) -> str:
    return (fixtures_dir / "listing_sample.html").read_text()
