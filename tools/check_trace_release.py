"""Exercise the release gate with disposable copies. Never modify the publication."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
from data_trace import TraceError, require
from publish_trace import build_document, read
from trace_status import record
from verify_fx import replay


def check(directory):
    doc = read(directory / "trace.json")
    raw = (directory / "trace-raw.json").read_bytes()
    latest = read(directory / "latest.json")
    series = read(directory / "series.json")
    replay(doc, raw)

    def candidate(quote, source):
        return build_document(quote, series, source, doc["corrections"],
                              doc["code_version"], doc["checked_at"])

    require(candidate(latest, json.loads(raw)) == (doc, raw), "DIFFERENT_RELEASE")
    with TemporaryDirectory() as temp:
        state = Path(temp)
        success = record(state, directory)
        require(success["base_date"] == doc["base_date"], "STATUS_DATE")
        for expected in ("CALC_MISMATCH", "MISSING_SESSION"):
            quote, source = deepcopy(latest), json.loads(raw)
            if expected == "CALC_MISMATCH":
                quote["change"] += 1
            else:
                next(s for s in source["series"] if s["item"] == "0000002")["rows"].pop()
            try:
                candidate(quote, source)
            except TraceError as exc:
                require(str(exc) == expected, "WRONG_FAILURE")
            else:
                raise RuntimeError("Invalid release accepted")
            delayed = record(state, directory, "TRACE_BLOCKED")
            require(delayed["status"] == "delayed" and delayed["base_date"] == success["base_date"]
                    and delayed["last_success_at"] == success["last_success_at"]
                    and (state / "trace.json").read_bytes() == (directory / "trace.json").read_bytes()
                    and (state / "trace-raw.json").read_bytes() == raw, "LOST_PREVIOUS")
            print("Blocked", expected, "retained", delayed["base_date"], "in isolated test")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
