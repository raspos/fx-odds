import { useEffect, useRef, useState } from "react";
import { fmt, J } from "../lib";

type Observation = {
  id: string; item: string; name: string; date: string; unit: string; value: string; fetched_at: string;
};
type Metric = {
  id: string; key: string; label: string; unit: string; value: number; recalculated: number; decimals: number;
  formula: string; comparison_date: string | null; inputs: string[]; status: string;
};
type Trace = {
  schema_version: string; project_id: string; base_date: string; checked_at: string; code_version: string;
  status: string; source: { name: string; url: string; dataset: string }; raw_sha256: string;
  observations: Observation[]; records: Metric[];
  corrections: { id: string; date: string; reason: string; before: string; after: string }[];
};

const names: Record<string, string> = { KRW: "원화", JPY: "엔화", CNY: "위안화", TWD: "대만 달러" };
const rates = ["spot", "change", "change_pct", "jpy100"];
const keys = [...rates, ...Object.keys(names).flatMap(c => [`ytd_${c}`, `rank_${c}`])];
const statusUrl = "https://raw.githubusercontent.com/raspos/fx-odds/trace-status/status.json";
const kst = (iso: string) => new Date(iso).toLocaleString("sv-SE", { timeZone: "Asia/Seoul" });

// A cached proof from a different release must never attest to the current headline.
function matches(t: Trace, latest: J) {
  if (t?.schema_version !== "1.0" || t.project_id !== "fx-odds" || t.status !== "verified"
      || t.base_date !== latest.base_date || !Number.isFinite(Date.parse(t.checked_at))
      || t.source?.dataset !== "731Y001" || !t.source.url.startsWith("https://ecos.bok.or.kr/")
      || !Array.isArray(t.records) || !Array.isArray(t.observations) || !Array.isArray(t.corrections)) return false;
  const byKey = Object.fromEntries(t.records.map(r => [r.key, r]));
  return keys.every(k => byKey[k]?.status === "verified" && Number.isFinite(byKey[k].value)
      && byKey[k].value === byKey[k].recalculated
      && byKey[k].inputs.every((id: string) => t.observations.some(o => o.id === id)))
    && byKey.spot.value === latest.spot && byKey.change.value === latest.change
    && byKey.change_pct.value === latest.change_pct && byKey.change.comparison_date === latest.prev_date;
}

export function useDataTrace(latest: J) {
  const [trace, setTrace] = useState<Trace | null>(null);
  const [failedAt, setFailedAt] = useState(0);
  useEffect(() => {
    if (!latest) return;
    const controller = new AbortController();
    const load = (url: string) => fetch(url, { cache: "no-cache", signal: controller.signal })
      .then(r => r.ok ? r.json() : null);
    // Neither an unavailable proof nor a GitHub outage should hold up the existing charts.
    load("data/trace.json").then(t => setTrace(matches(t, latest) ? t : null)).catch(() => {});
    load(statusUrl).then(s => {
      if (s?.status === "delayed") setFailedAt(Date.parse(s.checked_at));
    }).catch(() => {});
    return () => controller.abort();
  }, [latest]);
  // meta.json on the last published site cannot age while publication is blocked.
  const age = latest && Date.now() - Date.parse(`${latest.base_date}T00:00:00+09:00`);
  const delayed = failedAt > (trace ? Date.parse(trace.checked_at) : 0) || age >= 5 * 86400000;
  return { trace, delayed };
}

function Downloads({ trace }: { trace: Trace }) {
  const [proof, setProof] = useState("");
  const [raw, setRaw] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const url = (data: BlobPart) => URL.createObjectURL(new Blob([data], { type: "application/json" }));
    const proofUrl = url(JSON.stringify(trace, null, 2));
    setProof(proofUrl);
    let rawUrl = "";
    fetch("data/trace-raw.json", { cache: "no-cache", signal: controller.signal }).then(async r => {
      if (!r.ok) throw new Error();
      const bytes = await r.arrayBuffer();
      const hash = await crypto.subtle.digest("SHA-256", bytes);
      if (controller.signal.aborted) return;
      const hex = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, "0")).join("");
      if (hex !== trace.raw_sha256) {
        setError("원자료 파일의 해시가 검증 기록과 다릅니다. 새로고침 후 다시 확인해 주세요.");
        return;
      }
      rawUrl = url(bytes);
      setRaw(rawUrl);
    }).catch(() => {
      if (!controller.signal.aborted) setError("원자료 파일을 확인할 수 없습니다. 잠시 후 다시 열어 주세요.");
    });
    return () => {
      controller.abort();
      URL.revokeObjectURL(proofUrl);
      if (rawUrl) URL.revokeObjectURL(rawUrl);
    };
  }, [trace]);
  return <div className="flex flex-wrap items-center gap-x-5 text-[13px]">
    {raw ? <a href={raw} download={`trace-raw-${trace.base_date}.json`}>원자료 내려받기</a>
      : <span role="status">{error || "원자료 확인 중…"}</span>}
    {proof && <a href={proof} download={`trace-${trace.base_date}.json`}>계산 근거 내려받기</a>}
  </div>;
}

function Evidence({ rows, observations }: { rows: Metric[]; observations: Observation[] }) {
  const ids = new Set(rows.flatMap(r => r.inputs));
  const formulas = [...new Set(rows.map(r => r.formula))];
  return <details>
    <summary>계산식과 원자료</summary>
    <dl className="space-y-3 pb-3">
      {formulas.map(f => <div key={f}>
        <dt className="font-semibold">{rows.filter(r => r.formula === f).map(r => r.label).join(" · ")}</dt>
        <dd>{f}</dd>
      </div>)}
    </dl>
    {observations.filter(o => ids.has(o.id)).map(o => <div key={o.id} className="trace-input">
      <div className="flex flex-wrap justify-between gap-x-2">
        <span>{o.date} · {o.name}</span><strong className="ml-auto">{o.value} {o.unit}</strong>
      </div>
      <p>항목 {o.item} · 수집 {kst(o.fetched_at)} KST</p>
    </div>)}
  </details>;
}

function number(r: Metric, field: "value" | "recalculated") {
  const value = r[field];
  const sign = value > 0 && (r.key.startsWith("change") || r.key.startsWith("ytd_")) ? "+" : "";
  return sign + fmt(value, r.decimals);
}

function Report({ trace }: { trace: Trace }) {
  const byKey = Object.fromEntries(trace.records.map(r => [r.key, r]));
  const usd = (metric: Metric, day: string | null) => trace.observations.find(o =>
    o.item === "0000001" && o.date === day && metric.inputs.includes(o.id));
  const spot = usd(byKey.spot, trace.base_date);
  const yearEnd = usd(byKey.ytd_KRW, byKey.ytd_KRW.comparison_date);
  const currencies = Object.keys(names).sort((a, b) => byKey[`rank_${a}`].value - byKey[`rank_${b}`].value);
  const fields = ["value", "recalculated"] as const;
  return <div className="px-4 pb-5 sm:px-6">
    <div className="mt-4 font-semibold">원/달러 ECOS 매매기준율 {number(byKey.spot, "value")}원</div>
    <p>원/달러 수집 시각 {spot ? `${kst(spot.fetched_at)} KST` : "확인 불가"}</p>
    <p><b>독립 재계산 일치</b> · 검증 {kst(trace.checked_at)} KST</p>
    <a href={trace.source.url} target="_blank" rel="noopener noreferrer">{trace.source.name} · 통계표 {trace.source.dataset} 검색</a>
    <p>원·달러 매매기준율은 전 영업일 거래를 반영합니다. 서울 외환시장 15시 30분 종가와 Yahoo 장중 참고 시세는 계산에서 제외했습니다.</p>
    <Downloads trace={trace} />

    <h3>환율과 직전 공표일 대비 변동</h3>
    <p>{byKey.change.comparison_date} → {trace.base_date} · 원/달러 환율이 오르면 원화 가치는 하락합니다.</p>
    <table aria-label="환율 검증 결과">
      <thead><tr><th>지표 · 단위</th><th>게시값</th><th>독립 재계산</th></tr></thead>
      <tbody>{rates.map(key => {
        const r = byKey[key];
        return <tr key={key}><th scope="row">{r.label} <small>({r.unit})</small>
          {key === "jpy100" && <small className="block">ECOS 직접 공표값</small>}</th>
          {fields.map(f => <td key={f}>{number(r, f)}</td>)}</tr>;
      })}</tbody>
    </table>
    <Evidence rows={rates.map(k => byKey[k])} observations={trace.observations} />

    <h3>연초 대비 달러 기준 통화 가치</h3>
    <p>전년 마지막 공표일 {byKey.ytd_KRW.comparison_date} → {trace.base_date} · 변동률이 높을수록 상위입니다. 반올림 전 값이 같으면 공동 순위입니다.</p>
    <table aria-label="통화별 가치 변동률과 순위 검증 결과">
      <thead><tr><th>통화</th><th>게시값 · 순위</th><th>재계산 · 순위</th></tr></thead>
      <tbody>{currencies.map(c => <tr key={c}><th scope="row">{names[c]} <small>{c}</small></th>
        {fields.map(f => <td key={f}>{number(byKey[`ytd_${c}`], f)}% · {number(byKey[`rank_${c}`], f)}위</td>)}
      </tr>)}</tbody>
    </table>
    <p className="mt-3">1원의 달러 가치는 원/달러 매매기준율의 역수입니다. 환율이 하락하면 원화 가치는 오르며, 두 변동률은 계산 기준이 달라 크기도 다릅니다.</p>
    <p className="mt-1"><b>원화 가치 변동률</b> = (전년 말 환율 ÷ 기준일 환율 − 1) × 100</p>
    {yearEnd && spot && <p>({fmt(Number(yearEnd.value), 2)} ÷ {fmt(Number(spot.value), 2)} − 1) × 100 ≈ {number(byKey.ytd_KRW, "value")}%</p>}
    <Evidence rows={currencies.flatMap(c => [byKey[`ytd_${c}`], byKey[`rank_${c}`]])} observations={trace.observations} />

    <h3>정정 이력</h3>
    {trace.corrections.length ? trace.corrections.map((c, i) => <p key={i}>
      {c.date} · {c.reason}<br />{c.id} · {c.before} → {c.after}
    </p>) : <p>기록된 정정이 없습니다.</p>}
    <details>
      <summary>코드 버전과 원자료 해시</summary>
      <p>코드 버전 {trace.code_version}</p>
      <p>SHA-256 <code>{trace.raw_sha256}</code></p>
      <p>해시는 내려받은 파일이 검증 당시 파일과 같은지 확인하는 데 쓰입니다. 원자료의 정확성을 보증하지 않습니다.</p>
    </details>
  </div>;
}

export function DataTrace({ trace }: { trace: Trace }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" aria-haspopup="dialog" className="trace-link"
      onClick={() => { setOpen(true); dialog.current?.showModal(); }}>DATA TRACE</button>
    <dialog ref={dialog} className="trace num" aria-labelledby="trace-title" onClose={() => setOpen(false)}>
      <form method="dialog" className="sticky top-0 flex items-center justify-between px-4 sm:px-6">
        <h2 id="trace-title" className="font-bold">DATA TRACE · 기준일 {trace.base_date}</h2>
        <button className="min-h-11 min-w-11">닫기</button>
      </form>
      {open && <Report trace={trace} />}
    </dialog>
  </>;
}
