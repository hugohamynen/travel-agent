"""ascraper — Airbnb scraper emitting typed JSON for downstream LLM agents."""

__version__ = "0.1.2"


def main() -> None:
    """Entry point wired from pyproject.toml `[project.scripts]`."""
    from ascraper.cli import app

    app()
