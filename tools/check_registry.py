"""Checks registry/services.json: required fields, allowed statuses, unique keys. Exit 1 with the problems listed."""
import json
import sys
from pathlib import Path

STATUS = {"planned", "in_development", "live", "deprecated"}
REQUIRED = ("key", "name", "status", "purpose", "auth", "usedBy", "credentials", "perTenantQuota", "documentation")


def problems(path: Path) -> list[str]:
    reg = json.loads(path.read_text(encoding="utf-8"))
    out, seen = [], set()
    for s in reg["services"]:
        for k in REQUIRED:
            if k not in s or s[k] in ("", None):
                out.append(f"{s.get('key', '?')}: missing {k}")
        if s.get("status") not in STATUS:
            out.append(f"{s.get('key')}: status must be one of {sorted(STATUS)}")
        if s.get("key") in seen:
            out.append(f"{s.get('key')}: duplicate key")
        seen.add(s.get("key"))
        if "secret" in json.dumps(s).lower().replace("credentials", ""):
            out.append(f"{s.get('key')}: the registry must name credentials, never hold them")
    return out


if __name__ == "__main__":
    found = problems(Path(__file__).resolve().parents[1] / "registry" / "services.json")
    print("\n".join(found) if found else "registry ok")
    sys.exit(1 if found else 0)
