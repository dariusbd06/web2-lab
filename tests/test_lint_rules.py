"""D-015: lint uses Ruff's classic rule set, whatever the Ruff version or repository config."""
from fastapi.testclient import TestClient

from app.analyzer.checks import RUFF_COMMAND


def test_ruff_selects_the_classic_rules() -> None:
    position = RUFF_COMMAND.index("--select")
    assert RUFF_COMMAND[position + 1] == "E4,E7,E9,F"
    assert RUFF_COMMAND[-1] == "."
    assert "--isolated" in RUFF_COMMAND and "--no-cache" in RUFF_COMMAND


def test_guide_names_the_rules(client: TestClient) -> None:
    assert "E4, E7, E9 and F" in client.get("/docs").text
