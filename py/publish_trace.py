"""Final release gate. The only offline mode requires an explicit ECOS evidence file."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import fx_values
import verify_fx
from data_trace import TraceError, encode, require, sha256, validate_schema
from ecos_evidence import HEADERS, ITEMS, KST, SOURCE, USD, collect, observations

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "web/public/data"


def read(path):
    return json.loads(path.read_bytes())


def check_ledger(db, rows, base):
    """Compare every available published session to a separate ECOS request."""
    from fetch import ECOS_ITEMS

    by_item = {item: {r["date"]: Decimal(r["value"]) for r in rows if r["item"] == item}
               for item in ITEMS}
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        for item, expected in by_item.items():
            name = ECOS_ITEMS[item][0]
            actual = {}
            for day, value, source, available in conn.execute(
                    "SELECT observed_date, value, source, available_at FROM obs "
                    "WHERE series=? AND observed_date>=? ORDER BY observed_date",
                    (name, min(expected))):
                require(source == "ecos" and available == day, "LEDGER_BASIS")
                actual[day] = Decimal(str(value))
            require(actual and max(actual) <= base, "LEDGER_DATE")
            # USD-only releases intentionally lag for the three cross rates.
            # Their missing tail comes directly from the same-date official release.
            end = max(actual)
            require(item != USD or end == base, "LEDGER_BEHIND")
            for day, price in expected.items():
                if day <= end:
                    require(actual.get(day) == price, "LEDGER_MISMATCH")
            for year in (int(base[:4]) - 1, int(base[:4])):
                dates = sorted(d for d in expected if d.startswith(str(year)))
                if dates:
                    # A holiday must not be backfilled as a trading day.
                    limit = base if year == int(base[:4]) else f"{year}-12-31"
                    require(all(d in expected for d in actual if dates[0] <= d <= limit),
                            "EXTRA_SESSION")


def build_document(latest, series, evidence, corrections, version, checked):
    rows = observations(evidence)
    raw = encode({**HEADERS, "base_date": latest["base_date"], **evidence})
    current, records = verify_fx.recalculate(rows)
    require(latest["base_date"] == current and latest["prev_date"] == records[1]["comparison_date"],
            "RELEASE_DATE")
    require("731Y001" in latest["definition"] and "매매기준율" in latest["definition"]
            and "731Y003" not in latest["definition"] and "ECOS" in latest["source"], "LATEST_BASIS")
    price = {r["date"]: Decimal(r["value"]) for r in rows if r["item"] == USD}
    require(Decimal(str(latest["prev_close"])) == price[latest["prev_date"]], "PREVIOUS_PRICE")
    dates, values = series["dates"], series["usdkrw"]
    require(len(dates) == len(values) and dates == sorted(set(dates))
            and dates[-2:] == [latest["prev_date"], current], "SERIES_DATE")
    chart = dict(zip(dates, values))
    require(all(chart.get(d) == float(v) for d, v in price.items()), "SERIES_PRICE")
    calculated = fx_values.calculate(latest, rows)
    require(calculated.keys() == {r["key"] for r in records}, "INCOMPLETE_RESULTS")
    for r in records:
        r.update(value=calculated[r["key"]], status="verified")
    doc = {"schema_version": "1.0", "project_id": "fx-odds", "base_date": current,
           "code_version": version, "checked_at": checked, "source": SOURCE.copy(), "raw_sha256": sha256(raw),
           "status": "verified", "observations": rows, "records": records, "corrections": corrections}
    verify_fx.replay(doc, raw)
    return doc, raw


def revision_allowed(corrections, identifier, old, new):
    return any(c["id"] == identifier and Decimal(c["before"]) == Decimal(str(old))
               and Decimal(c["after"]) == Decimal(str(new)) for c in corrections)


def previous_release():
    """Read the last actual deployment. A failed first attempt can have only status.json."""
    ref = "refs/heads/trace-status"
    if not subprocess.check_output(["git", "ls-remote", "--heads", "origin", ref], cwd=ROOT):
        return None
    subprocess.run(["git", "fetch", "origin", ref], cwd=ROOT, check=True)
    status = json.loads(subprocess.check_output(["git", "show", "FETCH_HEAD:status.json"], cwd=ROOT))
    if status["last_success_at"] is None:
        return None
    return json.loads(subprocess.check_output(["git", "show", "FETCH_HEAD:trace.json"], cwd=ROOT))


def check_previous(previous, current):
    if previous is None:
        return
    require(previous["base_date"] <= current["base_date"], "RELEASE_ROLLBACK")
    history = previous["corrections"]
    require(current["corrections"][:len(history)] == history, "CORRECTION_REWRITE")
    additions = current["corrections"][len(history):]
    # Includes cross rates published alongside a USD-only release before SQLite caught up.
    for group in ("observations", "records"):
        prior = {r["id"]: r["value"] for r in previous[group]}
        for r in current[group]:
            old = prior.get(r["id"])
            if old is not None and Decimal(str(old)) != Decimal(str(r["value"])):
                require(revision_allowed(additions, r["id"], old, r["value"]), "UNRECORDED_REVISION")


def check_existing_rates(before, after, corrections):
    """A full refresh may add days, but cannot silently remove or revise a published rate."""
    from fetch import ECOS_ITEMS

    for item, (series, _) in ECOS_ITEMS.items():
        query = "SELECT observed_date,value FROM obs WHERE series=?"
        current = dict(after.execute(query, (series,)))
        for day, price in before.execute(query, (series,)):
            require(day in current, "HISTORY_REMOVED")
            if price != current[day]:
                identifier = f"ECOS:731Y001:{item}:{day}"
                require(revision_allowed(corrections, identifier, price, current[day]), "UNRECORDED_REVISION")


def guard_history(corrections):
    for filename in ("live_forecasts.csv", "snapshots.csv"):
        committed = subprocess.check_output(["git", "show", f"HEAD:data/{filename}"], cwd=ROOT)
        current = (DATA / filename).read_bytes()
        require(current.replace(b"\r\n", b"\n").startswith(committed.replace(b"\r\n", b"\n")),
                "HISTORY_REWRITE")
    # Compare against the checkout, including a prior USD-only publication.
    previous = subprocess.check_output(["git", "show", "HEAD:data/fx.sqlite"], cwd=ROOT)
    with sqlite3.connect(":memory:") as old, sqlite3.connect(
            (DATA / "fx.sqlite").as_uri() + "?mode=ro", uri=True) as new:
        old.deserialize(previous)
        check_existing_rates(old, new, corrections)


def new_session_during_collection(evidence, previous, today):
    """Classify a changing last session only. Never return a substitute payload."""
    if not previous or previous.get("status") != "verified" or evidence.get("as_of") != today:
        return False
    prior = previous["base_date"]
    if prior[:4] != today[:4] or prior >= today or evidence.get("base_date") not in (prior, today):
        return False
    # observations() already validated all fields/dates before the calendar check.
    # Only the new KST day may be absent from one or more series.
    by_item = {s["item"]: {day: Decimal(v) for day, v, _ in s["rows"]}
               for s in evidence["series"]}
    if set(by_item) != set(ITEMS) or not any(today in rows for rows in by_item.values()):
        return False
    for item, rows in by_item.items():
        if prior not in rows:
            return False
        old = {r["date"]: Decimal(r["value"]) for r in previous["observations"]
               if r["item"] == item}
        start = (date.fromisoformat(evidence["base_date"]) - timedelta(days=14)).isoformat()
        required = {d: v for d, v in old.items() if d[:4] < today[:4] or d >= start}
        if {day: v for day, v in rows.items() if day != today} != required:
            return False
    return True


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--evidence", type=Path, help="offline replay only, never used in Actions")
    p.add_argument("--full", action="store_true", help="daily collector must have succeeded")
    args = p.parse_args()
    corrections = read(DATA / "trace_corrections.json")
    guard_history(corrections)
    latest, series = read(OUT / "latest.json"), read(OUT / "series.json")
    base = date.fromisoformat(latest["base_date"])
    now = datetime.now(KST).date()
    require(base <= now, "FUTURE_RELEASE")
    if args.full:
        from fetch import ECOS_ITEMS
        status = read(DATA / "fetch_status.json")
        require(not status.get("fatal") and all(isinstance(status["ecos"].get(name), int)
                and status["ecos"][name] > 0 for name, _ in ECOS_ITEMS.values()), "COLLECTION_FAILED")
    if args.evidence:
        require(not os.getenv("GITHUB_ACTIONS"), "OFFLINE_NOT_ALLOWED")
        evidence = read(args.evidence)
    else:
        evidence = collect(base, now)
    try:
        rows = observations(evidence)
    except TraceError as exc:
        if (args.full and not args.evidence and os.getenv("GITHUB_EVENT_NAME") == "schedule"
                and str(exc) in ("RELEASE_DATE", "MISSING_SESSION")
                and new_session_during_collection(evidence, previous_release(), now.isoformat())):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as output:
                print("calendar_wait=true", file=output)
        raise  # always block this candidate, including a changing session
    check_ledger(DATA / "fx.sqlite", rows, latest["base_date"])
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    doc, raw = build_document(latest, series, evidence, corrections, revision, stamp)
    if os.getenv("GITHUB_ACTIONS"):
        check_previous(previous_release(), doc)
    status = {"schema_version": "1.0", "project_id": "fx-odds", "service_type": "watch",
              "status": "verified", "checked_at": stamp, "base_date": doc["base_date"],
              "last_success_at": stamp, "error_code": None,
              "report_url": "https://fx.databrew.co.kr/data/trace.json"}
    validate_schema("trace-status", status)
    (OUT / "trace-raw.json").write_bytes(raw)
    (OUT / "trace.json").write_bytes(encode(doc))
    (OUT / "trace-status.json").write_bytes(encode(status))
    print("DATA TRACE", doc["base_date"], len(doc["records"]), doc["raw_sha256"])


if __name__ == "__main__":
    main()
