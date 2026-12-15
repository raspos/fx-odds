"""Optional offline browser check of the built site. Requires Playwright + Chrome."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
from verify_fx import replay

DIST = ROOT / "web/dist"
latest = json.loads((DIST / "data/latest.json").read_bytes())
scenario = "ok"


def respond(route):
    url = urlsplit(route.request.url)
    if url.hostname == "fx.test":
        path = DIST / (url.path.lstrip("/") or "index.html")
        if path.name == "trace-raw.json" and scenario == "tamper":
            return route.fulfill(body=b"{}")
        if path.name == "trace.json" and scenario == "stale":
            trace = json.loads(path.read_bytes())
            trace["base_date"] = latest["prev_date"]
            return route.fulfill(json=trace)
        if path.is_file() and DIST in path.resolve().parents:
            return route.fulfill(path=path)
    if url.path.endswith("status.json"):
        return route.fulfill(json={"status": "delayed" if scenario == "delayed" else "verified",
                                   "checked_at": (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()},
                             headers={"Access-Control-Allow-Origin": "*"})
    if url.path.endswith("quote.json"):
        return route.fulfill(json={"price": 1234.5, "time": "2026-12-14T12:45+09:00"},
                             headers={"Access-Control-Allow-Origin": "*"})
    return route.abort()


def fits(locator):
    return locator.evaluate("el => el.scrollWidth <= el.clientWidth + 1")


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=os.getenv("TRACE_BROWSER", "chrome"), headless=True)
    page = browser.new_page(reduced_motion="reduce")
    page.set_default_timeout(20000)
    page.route("**/*", respond)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("https://fx.test/")
    button = page.get_by_role("button", name="DATA TRACE")
    dialog = page.get_by_role("dialog")
    for width in (375, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 850})
        for theme in ("light", "dark"):
            page.emulate_media(color_scheme=theme)
            button.focus()
            page.keyboard.press("Enter")
            dialog.wait_for()
            assert fits(page.locator("html")) and fits(dialog), (width, theme)
            assert dialog.locator("tbody tr").count() == 8
            dialog.locator("summary").first.click()
            assert dialog.get_by_text("계산식과 원자료").first.is_visible()
            assert fits(dialog), (width, theme, "evidence")
            if width == 375 and theme == "light":
                text = dialog.inner_text()
                for label in ("ECOS 매매기준율", "15시 30분 종가", "장중 참고 시세", "직접 공표값",
                              "역수", latest["base_date"], "수집 시각", "KST"):
                    assert label in text, label
                assert f"{latest['spot']:,.2f}" in text
                downloads = []
                for download_label in ("계산 근거 내려받기", "원자료 내려받기"):
                    with page.expect_download() as dl:
                        dialog.get_by_text(download_label).click()
                    downloads.append(dl.value.path().read_bytes())
                proof = json.loads(downloads[0])
                evidence = json.loads(downloads[1])
                replay(proof, downloads[1])
                assert evidence["base_date"] == latest["base_date"]
                assert "fetched_at" in evidence["columns"] and "매매기준율" in evidence["basis"]
                print(text[:760], flush=True)
            page.keyboard.press("Escape")
            dialog.wait_for(state="hidden")
            print(width, theme, "ok", flush=True)
    page.locator('input[type="date"]').first.fill(latest["prev_date"])
    button.wait_for(state="hidden")
    page.get_by_text("과거 자료 재계산", exact=True).first.wait_for()
    scenario = "delayed"
    page.reload()
    page.get_by_text("환율 갱신 지연").first.wait_for()
    button.wait_for()
    scenario = "tamper"
    button.click()
    dialog.get_by_text("원자료 파일의 해시", exact=False).wait_for()
    assert not dialog.get_by_text("원자료 내려받기").is_visible()
    page.keyboard.press("Escape")
    scenario = "stale"
    page.reload(wait_until="networkidle")
    page.locator(".tile.main").wait_for()
    assert not button.is_visible()
    assert not errors, errors
    print("downloads, history, delay, corrupt evidence, stale report ok")
    browser.close()
