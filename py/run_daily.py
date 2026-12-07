"""하루 1회 정규 배치: 수집 -> 분석 -> 정적 JSON. 수집이 실패해도 이전 정상 데이터로 빌드하며 meta.json 의 stale_warning 으로 알린다."""
import json, os, sys, traceback
from datetime import datetime, timezone
import fetch, build, news, ai_news, reports
from common import DATA, redact


def main(repair_flows=False) -> int:
    if repair_flows:
        # 이미 성공한 daily를 반복하지 않고 잘못 적재된 세 계열만 복구한다.
        path = DATA / "fetch_status.json"
        status = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        result = fetch.fetch_ecos_rates(names=fetch.SIGNED_SERIES)
        status.setdefault("ecos", {}).update(result)
        status["flow_repair"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "series": result}
        path.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
        print(redact(json.dumps({"flow_repair": result}, ensure_ascii=False)), flush=True)
        if set(result) != fetch.SIGNED_SERIES or any(not isinstance(n, int) or n <= 0 for n in result.values()):
            return 1
        build.main(write_live=False)  # 기존 공개 시점 예측·스냅샷 기록은 보존한다.
        return 0
    status = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        status.update(fetch.run())
    except Exception as e:  # 네트워크 전면 실패 -> 이전 DB 유지
        status["fatal"] = redact(repr(e))[:200]
        traceback.print_exc()
    try:
        status["naver"] = news.collect()
    except Exception as e:
        status["naver"] = {"ok": False, "why": redact(repr(e))[:200]}
    try:
        status["ai"] = ai_news.run()
        status["reports"] = reports.extract()
    except Exception as e:
        status["ai"] = {"ok": False, "why": redact(repr(e))[:200]}
    (DATA / "fetch_status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    os.environ["FXODDS_AI_COMMENT"] = "1"   # 전체 실행에서만 AI 코멘트를 새로 만든다
    build.main()
    return 0


if __name__ == "__main__":
    sys.exit(main(repair_flows="--repair-flows" in sys.argv))
