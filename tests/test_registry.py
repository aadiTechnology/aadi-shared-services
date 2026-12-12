import json
from pathlib import Path

from tools.check_registry import problems

PATH = Path(__file__).resolve().parents[1] / "registry" / "services.json"


def test_registry_is_valid():
    assert problems(PATH) == []


def test_every_planned_service_names_its_sprint_or_is_unscheduled():
    for s in json.loads(PATH.read_text(encoding="utf-8"))["services"]:
        if s["status"] == "planned":
            assert "sprint" in s or s["key"] == "llm"


def test_a_broken_entry_is_reported(tmp_path):
    bad = tmp_path / "r.json"
    bad.write_text(json.dumps({"services": [{"key": "x", "name": "X", "status": "maybe"}]}))
    found = problems(bad)
    assert any("status must be" in p for p in found) and any("missing purpose" in p for p in found)
