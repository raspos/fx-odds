"""Check the read-only probe and the writer's release contract together."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def workflow(file):
    return yaml.safe_load((ROOT / file).read_bytes())


def test_calendar_can_only_read_and_report_dates():
    doc = workflow("ecos-calendar.yml")
    trigger = doc.get("on", doc.get(True))
    assert set(trigger) == {"workflow_dispatch"}
    assert trigger["workflow_dispatch"]["inputs"]["published_date"]["required"] is True
    assert doc["permissions"] == {"contents": "read"}
    assert set(doc["jobs"]) == {"probe", "receipt"}
    probe, receipt = doc["jobs"]["probe"], doc["jobs"]["receipt"]
    assert probe["name"] == "Check ECOS 731Y001"
    assert probe["if"] == "github.ref == 'refs/heads/main'"
    assert probe["steps"][0]["with"]["persist-credentials"] is False
    step = next(s for s in probe["steps"] if s.get("id") == "calendar")
    assert step["run"] == "python py/official_rate.py probe"
    assert step["env"]["FX_PUBLISHED_DATE"] == "${{ inputs.published_date }}"
    assert step["env"]["ECOS_API_KEY"] == "${{ secrets.ECOS_API_KEY }}"
    assert probe["outputs"]["latest"] == "${{ steps.calendar.outputs.latest }}"
    assert receipt["needs"] == "probe"
    assert receipt["name"] == "ECOS_731Y001 ${{ inputs.published_date }} ${{ needs.probe.outputs.latest }}"
    assert "secrets" not in str(receipt)
    for forbidden in ["git push", "official_rate.py collect", "upload-pages", "deploy-pages", "run_daily.py"]:
        assert forbidden not in str(doc)


def test_official_dispatch_is_guarded_and_noop_does_not_publish():
    doc = workflow("daily.yml")
    trigger = doc.get("on", doc.get(True))
    assert trigger["schedule"] == [{"cron": "17 0 * * *"}]
    assert trigger["workflow_dispatch"]["inputs"]["expected_date"]["type"] == "string"
    assert doc["concurrency"] == "daily"
    jobs = doc["jobs"]
    job = jobs["update"]
    assert "!inputs.official_only" in job["env"]["FULL"]
    steps = job["steps"]
    collect = next(s for s in steps if s.get("id") == "official")
    assert collect["if"] == "inputs.official_only"
    assert collect["env"]["FX_EXPECTED_DATE"] == "${{ inputs.expected_date }}"
    skip = next(s for s in steps if s.get("name") == "NO_NEW_RELEASE")
    assert skip["if"] == "inputs.official_only && steps.official.outputs.changed == 'false'"
    assert "steps.official.outputs.changed == 'true'" in job["outputs"]["publish"]
    assert "needs.update.outputs.publish == 'true'" in jobs["deploy"]["if"]
    for name in ("공식 환율 분석 및 원장 검증", "공식 환율 원장 커밋"):
        assert next(s for s in steps if s.get("name") == name)["if"] == "steps.official.outputs.changed == 'true'"
    assert "!inputs.official_only" in jobs["market"]["if"]
