"""Supplementary delayed KRW=X quote. The official ECOS series is independent."""
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sys
import time

import requests

KST = timezone(timedelta(hours=9))
URL = "https://query2.finance.yahoo.com/v8/finance/chart/KRW=X"
SOURCE = "Yahoo Finance KRW=X(비공식·지연)"


class Restricted(Exception):
    pass


def fetch():
    for attempt in range(2):
        try:
            r = requests.get(URL, params={"range": "1d", "interval": "5m"},
                             headers={"User-Agent": "Mozilla/5.0 (fx-odds quote)"},
                             timeout=(8, 20), allow_redirects=False)
        except requests.exceptions.SSLError:
            raise
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
            time.sleep(3)
            continue
        if r.status_code in (401, 403, 429):
            raise Restricted(r.status_code)
        if not attempt and r.status_code in (502, 503, 504) and "Retry-After" not in r.headers:
            time.sleep(3)
            continue
        if r.status_code != 200:
            raise ValueError("unexpected HTTP status")
        m = r.json()["chart"]["result"][0]["meta"]
        if m["symbol"] != "KRW=X" or m["currency"] != "KRW":
            raise ValueError("unexpected instrument")
        price, ts = m["regularMarketPrice"], m["regularMarketTime"]
        if (type(price) not in (int, float) or not math.isfinite(price)
                or not 800 < price < 2500 or type(ts) is not int):
            raise ValueError("quote requires review")
        return round(price, 2), datetime.fromtimestamp(ts, KST)


def read_json(path):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def write(path, doc):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(doc, ensure_ascii=False) + "\n", encoding="utf8")
    temp.replace(path)


def timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("missing timezone")
    return stamp.astimezone(KST)


def collect(path, now, resume=False):
    status_path = path.with_name("quote-status.json")
    status = read_json(status_path)
    if status_path.exists() and type(status.get("blocked")) is not bool:
        raise ValueError("invalid provider lock")
    if status.get("blocked") and resume is not True:
        return "SOURCE_BLOCKED"
    if now.weekday() >= 5 or not 9 <= now.hour < 17:
        return "OUTSIDE_COLLECTION_WINDOW"
    current = read_json(path)
    start = now.replace(minute=now.minute // 20 * 20, second=0, microsecond=0)
    # A valid unchanged response consumes the slot too. Keep this separate from
    # the provider lock and from the last published market observation.
    no_change_path = path.with_name("quote-no-change.json")
    no_change = read_json(no_change_path)
    if no_change and timestamp(no_change["checkedAt"]) >= start:
        return "ALREADY_CHECKED"
    if current and timestamp(current["fetched"]) >= start:
        return "ALREADY_CHECKED"
    run = {"run": os.getenv("GITHUB_RUN_ID"), "commit": os.getenv("GITHUB_SHA"),
           "checkedAt": now.isoformat(timespec="seconds")}
    try:
        price, at = fetch()
    except Restricted as e:
        write(status_path, {**run, "blocked": True, "http": e.args[0]})
        return "ACCESS_RESTRICTED"
    if at > now + timedelta(minutes=2):
        raise ValueError("future quote")
    previous = timestamp(current["time"]) if current else None
    minute = at.replace(second=0, microsecond=0)
    if previous and minute == previous and current["price"] != price:
        raise ValueError("conflicting quote within published minute")
    if (previous and minute <= previous) or now - at > timedelta(minutes=40):
        if resume is True and status.get("blocked"):
            write(status_path, {**run, "blocked": False, "result": "NO_NEW_QUOTE"})
        write(no_change_path, {**run, "result": "NO_NEW_QUOTE"})
        return "NO_NEW_QUOTE"
    write(path, {"price": price, "time": at.isoformat(timespec="minutes"), "source": SOURCE,
                 "fetched": now.isoformat(timespec="minutes"), **run})
    if resume is True and status.get("blocked"):
        write(status_path, {**run, "blocked": False, "result": "UPDATED"})
    return "UPDATED"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: quote.py path/to/quote.json")
    try:
        result = collect(Path(sys.argv[1]), datetime.now(KST), os.getenv("RESUME") == "true")
    except Exception as exc:
        raise SystemExit(f"quote validation failed: {type(exc).__name__}") from None
    print(result)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
            print(f"result={result}", file=out)
    elif result in {"ACCESS_RESTRICTED", "SOURCE_BLOCKED"}:
        sys.exit(1)
