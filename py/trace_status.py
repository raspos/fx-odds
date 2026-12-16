"""Prepare the trace-status branch without checking it out over the production tree."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def record(directory, release, error=None):
    path = directory / "status.json"
    if error:
        previous = json.loads(path.read_bytes()) if path.exists() else {}
        if error == "ECOS_PENDING" and previous.get("status") != "verified":
            error = "TRACE_BLOCKED"  # never clear a pre-existing hold by retrying
        status = {"schema_version": "1.0", "project_id": "fx-odds", "service_type": "watch",
                  "status": "delayed", "error_code": error,
                  "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "base_date": previous.get("base_date"), "last_success_at": previous.get("last_success_at"),
                  "report_url": "https://fx.databrew.co.kr/data/trace.json"}
    else:
        status = json.loads((release / "trace-status.json").read_bytes())
        for name in ("trace.json", "trace-raw.json"):
            (directory / name).write_bytes((release / name).read_bytes())
    path.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status


if __name__ == "__main__":
    record(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] or None)
