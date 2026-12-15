import { Component, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { J, fmt, pct, sgn } from "./lib";
import EChart, { usePalette } from "./components/EChart";
import { HorizonCard, ThresholdCalculator, Gauge, RangeChart } from "./components/Forecast";
import Radar from "./components/Radar";
import Scorecard from "./components/Scorecard";
import Methodology from "./components/Methodology";
import { TrendLines } from "./components/TrendLines";
import { Pressure } from "./components/Pressure";
import { News } from "./components/News";
import Volatility from "./components/Volatility";
import { DataTrace, useDataTrace } from "./components/DataTrace";

const FILES = ["latest", "series", "scorecard", "radar", "history", "meta", "fpi", "events", "news", "reports", "vol", "features", "live", "snapshots"] as const;

class Boundary extends Component<{ children: ReactNode }, { err: boolean }> {
  state = { err: false };
  static getDerivedStateFromError() { return { err: true }; }
  render() {
    if (!this.state.err) return this.props.children;
    return (<div className="card mt-6 p-4 text-sm">이 탭을 표시하는 중 오류가 났습니다. 예전 화면이 캐시에 남아 있을 때 생길 수 있습니다.
      <button className="btn ml-2" onClick={() => location.reload()}>새로고침</button></div>);
  }
}

function Section({ id, no, title, sub, children }: { id: string; no: string; title: string; sub: string; children: React.ReactNode }) {
  return (
    <section id={id} className="mt-6">
      <div className="mb-3">
        <div className="text-xs font-bold tracking-widest" style={{ color: "var(--ink-3)" }}>SECTION {no}</div>
        <h2 className="text-2xl font-extrabold">{title}</h2>
        <p className="text-sm" style={{ color: "var(--ink-2)" }}>{sub}</p>
      </div>
      <div className="space-y-4"><Boundary>{children}</Boundary></div>
    </section>
  );
}

function Pending({ title, items, why }: { title: string; items: string[]; why: string }) {
  return (
    <div className="card border-dashed p-4 sm:p-5">
      <div className="flex items-center gap-2"><span className="rounded-full px-2 py-0.5 text-xs font-bold" style={{ background: "var(--warn-bg)", color: "var(--warn-ink)" }}>준비 중</span><h3 className="text-lg font-bold">{title}</h3></div>
      <p className="mt-2 text-sm leading-relaxed" style={{ color: "var(--ink-2)" }}>{why}</p>
      <ul className="mt-2 list-disc pl-5 text-[13px] leading-relaxed" style={{ color: "var(--ink-3)" }}>{items.map((s) => <li key={s}>{s}</li>)}</ul>
      <p className="mt-2 text-xs" style={{ color: "var(--ink-3)" }}>가짜 수치로 채우지 않습니다. 지표 수집기와 백테스트가 완성되면 이 자리에 공개합니다.</p>
    </div>
  );
}

function ago(iso: string) {
  const t = new Date(iso).getTime(); if (!isFinite(t)) return "";
  const m = Math.max(0, Math.round((Date.now() - t) / 60000));
  return m < 60 ? `${m}분 전` : m < 1440 ? `${Math.floor(m / 60)}시간 전` : `${Math.floor(m / 1440)}일 전`;
}
const mdhm = (iso: string) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))} ${iso.slice(11, 16)}`;

function marketQuote(q: J) {
  if (!Number.isFinite(q?.price) || q.price <= 0 || typeof q.time !== "string"
      || !/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)$/.test(q.time)) return null;
  const at = Date.parse(q.time);
  if (!Number.isFinite(at) || at > Date.now() + 2 * 60000) return null;
  const time = new Date(at).toLocaleString("sv-SE", { timeZone: "Asia/Seoul" });
  return { price: q.price as number, at, label: time.slice(5, 16).replace("-", "/") };
}

export default function App() {
  const [D, setD] = useState<Record<string, J> | null>(null);
  const [err, setErr] = useState("");
  const [asOf, setAsOf] = useState<string | null>(null);
  const [quote, setQuote] = useState<ReturnType<typeof marketQuote>>(null);
  const { trace, delayed } = useDataTrace(D?.latest);
  useEffect(() => {  // 시장 시세(참고): quote 브랜치의 한 파일. 실패해도 화면은 정상 동작한다
    fetch("https://raw.githubusercontent.com/raspos/fx-odds/quote/quote.json", { cache: "no-cache" }).then((r) => (r.ok ? r.json() : null)).then(marketQuote).then(setQuote).catch(() => {});
  }, []);
  const [tab, setTab] = useState<string>(() => (location.hash.slice(1) || "s1"));
  useEffect(() => { location.hash = tab; }, [tab]);

  useEffect(() => {
    Promise.all(FILES.map((f) => fetch(`data/${f}.json`, { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error(f); return r.json(); }).catch((e) => { if (f === "vol" || f === "features" || f === "live" || f === "snapshots") return null; throw e; })))
      .then((arr) => setD(Object.fromEntries(FILES.map((f, i) => [f, arr[i]]))))
      .catch((e) => setErr(`데이터를 불러오지 못했습니다: ${e.message}`));
  }, []);

  const hist: J[] = D?.history.origins ?? [];
  const entry = useMemo(() => {
    if (!asOf) return null;
    let lo: J = null; for (const o of hist) { if (o.d <= asOf) lo = o; else break; } return lo;
  }, [asOf, hist]);
  const histMode = !!asOf && !!entry && entry.d !== D?.latest.base_date;

  if (err) return <div className="p-8">{err}</div>;
  if (!D) return <div className="p-8" style={{ color: "var(--ink-3)" }}>불러오는 중…</div>;
  const L = D.latest, M = D.meta;
  const first = hist[0]?.d, last = L.base_date;
  const qOld = quote && Date.now() - quote.at > 40 * 60000;

  return (
    <div className="mx-auto max-w-5xl px-4 pb-24 sm:px-6">
      <div className="-mx-4 flex items-center gap-1 overflow-x-auto whitespace-nowrap border-b px-4 py-1.5 text-[12px] sm:-mx-6 sm:px-6" style={{ borderColor: "var(--line)", background: "var(--surface-2)" }} aria-label="서비스 전환">
        <span style={{ color: "var(--ink-3)" }}>서비스</span>
        <a href="https://bok.databrew.co.kr/" className="rounded-full px-2.5 py-0.5" style={{ color: "var(--ink-2)" }}>BOK워치 · 금통위 금리 결정 ↗</a>
        <span className="rounded-full px-2.5 py-0.5 font-bold" style={{ background: "var(--ink)", color: "var(--bg)" }} aria-current="page">FX워치 · 환율의 확률과 압력</span>
        <a href="https://debt.databrew.co.kr/" className="rounded-full px-2.5 py-0.5" style={{ color: "var(--ink-2)" }}>DEBT워치 · 빚과 차환압력 ↗</a>
        <a href="https://apt.databrew.co.kr/" className="rounded-full px-2.5 py-0.5" style={{ color: "var(--ink-2)" }}>APT워치 · 서울 아파트 시장심리 ↗</a>
        <a href="https://gaemi.databrew.co.kr/" className="rounded-full px-2.5 py-0.5" style={{ color: "var(--ink-2)" }}>개미 지수 · 개미는 역지표일까 ↗</a>
      </div>
      <header className="sticky top-0 z-10 -mx-4 border-b px-4 py-3 sm:-mx-6 sm:px-6" style={{ background: "color-mix(in srgb, var(--bg) 92%, transparent)", borderColor: "var(--line)", backdropFilter: "blur(8px)" }}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <a className="mr-auto flex items-center gap-2.5" href="./" title="처음 화면으로 새로고침" onClick={(e) => { e.preventDefault(); location.href = location.pathname + location.search.split("#")[0]; location.reload(); }} style={{ color: "inherit", textDecoration: "none" }}>
            <img src="logo.svg" alt="" width={40} height={40} style={{ flex: "none", display: "block" }} />
            <div>
              <h1 className="text-xl font-black tracking-tight">FX워치</h1>
              <p className="text-xs" style={{ color: "var(--ink-2)" }}>환율의 확률과 압력을 읽다</p>
            </div>
          </a>
          <div className="text-right text-[11px] leading-tight num" style={{ color: "var(--ink-3)" }} title="자료 수집·분석이 마지막으로 끝난 시각(한국시간)">
            <div>갱신</div><div className="text-[12px] font-semibold" style={{ color: "var(--ink-2)" }}>{mdhm(M.updated_at)}</div><div>{ago(M.updated_at)}</div>
          </div>
          <label className="flex items-center gap-2 text-xs" style={{ color: "var(--ink-2)" }}>
            기준일
            <input type="date" min={first} max={last} value={asOf ?? last} onChange={(e) => setAsOf(e.target.value && e.target.value < last ? e.target.value : null)}
              className="num rounded-lg border px-2 py-1 text-sm" style={{ background: "var(--surface)", borderColor: "var(--line)", color: "var(--ink)" }} />
          </label>
          {asOf && <button className="btn" onClick={() => setAsOf(null)}>최신으로</button>}
        </div>
        <nav className="tabs" role="tablist">
          {[["s1", "환율의 미래"], ["s2", "압력·뉴스"], ["s7", "변동성"], ["s3", "동조화 레이더"], ["s5", "예측 성적표"], ["s6", "방법론"]].map(([id, t]) => (
            <button key={id} role="tab" aria-selected={tab === id} className="tab" onClick={() => { setTab(id); window.scrollTo(0, 0); }}>{t}</button>))}
        </nav>
      </header>

      {(() => {
        // 상단 6칸: 모두 선택한 기준일 값을 쓰고, 과거 시점에 복원할 수 없는 값은 '당시 자료 없음'으로 둔다
        const d0: string = histMode ? entry.d : L.base_date;
        const at = (dates: string[], arr: (number | null)[]) => { let lo = -1; for (let i = 0; i < dates.length; i++) { if (dates[i] <= d0) lo = i; else break; } return lo >= 0 && dates[lo] === d0 ? arr[lo] : null; };
        const fpiV = histMode ? at(D.fpi.history.dates, D.fpi.history.fpi) : D.fpi.latest.fpi;
        const fpiC = histMode ? at(D.fpi.history.dates, D.fpi.history.coverage) : D.fpi.latest.coverage;
        const fxv = D.vol ? (histMode ? at(D.vol.fxvi_3y.dates, D.vol.fxvi_3y.fxvi) : D.vol.latest.fxvi) : null;
        const rng = D.vol && !histMode ? D.vol.latest.range_won : null;
        const dim = { color: "var(--ink-3)" };
        return (<div className="tiles">
          <div className="tile main"><div className="k">{d0} · 원/달러 ECOS 매매기준율</div>
            <div className="flex flex-wrap items-center justify-between gap-x-1">
              <div className="v">{histMode ? fmt(entry.spot, 1) : fmt(L.spot, 2)}<small>원</small></div>
              {!histMode && trace && <DataTrace trace={trace} />}
            </div>
            <div className="s">{histMode ? "과거 자료 재계산" : L.change === 0 ? "보합 0.0원 (0.00%) 직전 공표일 대비" :
              <span style={{ color: L.change > 0 ? "var(--up)" : "var(--down)" }}>{L.change > 0 ? "▲" : "▼"} {sgn(L.change, 1)}원 ({sgn(L.change_pct, 2)}%) 직전 공표일 대비</span>}</div>
            {!histMode && quote && <div className="s live">Yahoo 장중 참고 시세 <b className="num">{fmt(quote.price, 1)}</b>원 · <span className="whitespace-nowrap">{quote.label} KST{qOld ? " 마지막 시세" : ""}</span></div>}</div>
          {(["7", "30"] as const).map((h) => {
            const e = histMode ? entry["h" + h] : null; const H = L.horizons[h]; const m = H.models[H.selected];
            const lo = e ? e.q[1] : m.pi80[0], hi = e ? e.q[5] : m.pi80[1], sp = histMode ? entry.spot : L.spot;
            return (<div key={h} className="tile"><div className="k">{h}일 후 80% 범위</div>
              <div className="v range">{fmt(lo, 0)}<small>~</small>{fmt(hi, 0)}</div>
              <div className="s">현재 대비 {sgn((lo / sp - 1) * 100, 1)}% ~ {sgn((hi / sp - 1) * 100, 1)}%</div></div>);
          })}
          <button className="tile text-left" onClick={() => setTab("s2")}><div className="k">뉴스 압력지수 (FSI) · 실험</div>
            {D.news.available && !histMode ? (<>
              <div className="v" style={{ color: D.news.npi >= 0 ? "var(--up)" : "var(--down)" }}>{sgn(D.news.npi, 0)}</div>
              <div className="s">{D.news.npi > 8 ? "원화 약세 압력 우세" : D.news.npi < -8 ? "원화 강세 압력 우세" : "뚜렷한 방향 없음"} · 확률 아님</div></>)
              : (<><div className="v" style={dim}>–</div><div className="s">{histMode ? "과거 뉴스 보존본 없음" : "수집 전"}</div></>)}</button>
          <button className="tile text-left" onClick={() => setTab("s2")}><div className="k">통계 압력지수 (FPI) · 실험</div>
            <div className="v" style={{ color: fpiV == null ? "var(--ink-3)" : fpiV >= 0 ? "var(--up)" : "var(--down)" }}>{fpiV == null ? "–" : sgn(fpiV, 1)}</div>
            <div className="s">{fpiV == null ? "당시 자료 없음" : `방향 압력 · 확률 아님${fpiC != null ? ` · 충족률 ${fmt(fpiC * 100)}%` : ""}`}</div></button>
          {D.vol && <button className="tile text-left last" onClick={() => setTab("s7")}><div className="k">변동성 지수 (FXVI)</div>
            <div className="v">{fxv == null ? <span style={dim}>–</span> : <>{fmt(fxv, 0)}<small>/ 100</small></>}</div>
            <div className="s">{fxv == null ? (histMode ? "당시 자료 없음" : "산출 보류") : `변동성의 역사적 수준${rng != null ? ` · 일중 ${fmt(rng, 1)}원` : ""}`}</div></button>}
        </div>);
      })()}
      {!histMode && delayed && !M.stale_warning && <div role="status" className="mt-4 rounded-md border p-3 text-sm" style={{ background: "var(--warn-bg)", color: "var(--warn-ink)", borderColor: "var(--warn-line)" }}>
        <b>환율 갱신 지연</b> · {L.base_date} 기준 자료를 유지하고 있습니다.</div>}
      {M.stale_warning && <div className="mt-4 rounded-lg p-3 text-sm" style={{ background: "var(--warn-bg)", color: "var(--warn-ink)", border: "1px solid var(--warn-line)" }}>
        ⚠ 자료가 {M.stale_days}일 전 기준입니다. 최근 수집이 실패했을 수 있어 이전 정상 데이터를 표시합니다.</div>}
      {M.sources.filter((x: J) => x.stale).map((x: J) => <div key={x.series} className="mt-3 rounded-lg p-3 text-sm" style={{ background: "var(--warn-bg)", color: "var(--warn-ink)", border: "1px solid var(--warn-line)" }}>
        ⚠ {x.name} 자료가 {x.age_days}일 전({x.last_obs}) 기준입니다(허용 {x.threshold_days}일 초과). 이전 정상 데이터를 표시합니다.</div>)}
      {(M.collector_failures ?? []).length > 0 && <div className="mt-3 rounded-lg p-3 text-sm" style={{ background: "var(--warn-bg)", color: "var(--warn-ink)", border: "1px solid var(--warn-line)" }}>
        ⚠ 최근 수집 일부 실패: {(M.collector_failures as J[]).map((c) => `${c.name}(${c.reason})`).join(" · ")}. 해당 자료는 직전 정상 값을 유지합니다.</div>}
      {M.failed_series.length > 0 && <div className="mt-3 rounded-lg p-3 text-sm" style={{ background: "var(--warn-bg)", color: "var(--warn-ink)" }}>최근 수집 실패: {M.failed_series.join(", ")}{M.fail_reason ? ` — 원인: ${M.fail_reason}` : ""}</div>}
      {histMode && <div className="mt-4 rounded-lg p-3 text-sm" style={{ background: "var(--warn-bg)", color: "var(--warn-ink)", border: "1px solid var(--warn-line)" }}>
        <b>과거 자료 재계산 · {entry.d}.</b> 기준일까지의 환율만으로 다시 계산한 값이며, 당시 실제로 공개된 전망이 아닙니다. 당시 보존된 뉴스·보고서·압력 지수는 아직 없어 표시하지 않습니다.</div>}

      {tab === "s1" && <Section id="s1" no="01" title="앞으로 한 달, 환율은 어디까지 움직일 수 있을까?" sub="방향을 맞히는 예측이 아니라 흔들릴 수 있는 범위를 추정합니다 · 과거 환율 변동으로 추정한 통계모형 값이며 옵션시장 내재확률이 아닙니다">
        <span id="s1-forecast" />
        {!histMode && <RangeChart S={D.series} L={L}>
          <details className="mt-1"><summary className="cursor-pointer text-[12px] font-semibold" style={{ color: "var(--ink-2)" }}>환율 정의와 출처 (펼치기)</summary>
            <div className="mt-1 text-[12px] leading-relaxed" style={{ color: "var(--ink-3)" }}>
              {quote && <div className="mb-1" style={{ color: "var(--ink-2)" }}>Yahoo 장중 참고 시세 <b className="num">{fmt(quote.price, 1)}원</b> ({quote.label} KST 기준 · 지연 시세 · 공식 기준값과 다를 수 있음{qOld ? " · 마지막 시세" : ""})</div>}
              관측일 <b className="num">{L.base_date}</b> · 한국은행 ECOS · {L.definition}. 매매기준율은 전 영업일의 거래를 반영합니다. 서울 외환시장 주간 종가는 당일 15시 30분의 거래 가격입니다. Yahoo 참고 시세에는 별도의 관측 시각이 표시됩니다. 상승은 달러당 원화값 상승(원화 약세), 하락은 원화 강세입니다.</div></details>
        </RangeChart>}
        {histMode ? (
          <div className="grid gap-4 md:grid-cols-2">
            {(["h7", "h30"] as const).map((k) => {
              const e = entry[k]; const hz = k === "h7" ? 7 : 30;
              if (!e) return <div key={k} className="card p-4">{hz}일 전망 자료 없음</div>;
              return (
                <div key={k} className="card p-4 sm:p-5">
                  <h3 className="text-lg font-bold">{hz}일 후 전망 <span className="text-xs font-normal" style={{ color: "var(--ink-3)" }}>(모형 {e.m} · 과거 자료 재계산)</span></h3>
                  <div className="num mt-2 text-3xl font-extrabold">{fmt(e.q[3], 1)}</div>
                  <div className="mt-3"><Gauge pUp={e.pu} /></div>
                  <table className="t mt-3"><tbody>
                    <tr><td>50% 구간</td><td className="num">{fmt(e.q[2], 1)} ~ {fmt(e.q[4], 1)}</td></tr>
                    <tr><td>80% 구간</td><td className="num">{fmt(e.q[1], 1)} ~ {fmt(e.q[5], 1)}</td></tr>
                    <tr><td>90% 구간</td><td className="num">{fmt(e.q[0], 1)} ~ {fmt(e.q[6], 1)}</td></tr>
                    <tr><td>이후 실현 환율</td><td className="num font-bold">{e.real == null ? "아직 목표일 전" : `${fmt(e.real, 1)} (${e.td})`}</td></tr>
                    {e.real != null && <tr><td>실현값의 위치</td><td className="num">{e.real >= e.q[0] && e.real <= e.q[6] ? (e.real >= e.q[1] && e.real <= e.q[5] ? (e.real >= e.q[2] && e.real <= e.q[4] ? "50% 구간 안" : "80% 구간 안") : "90% 구간 안") : "90% 구간 밖"}</td></tr>}
                  </tbody></table>
                </div>);
            })}
          </div>
        ) : (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              <HorizonCard hz={7} spot={L.spot} H={L.horizons["7"]} />
              <HorizonCard hz={30} spot={L.spot} H={L.horizons["30"]} />
            </div>
          </>
        )}
        {!histMode && <ThresholdCalculator L={L} />}
        <p className="text-[12px] leading-relaxed" style={{ color: "var(--ink-3)" }}>
          통계적 환율 전망(A)입니다. 환율 수익률과 변동성만으로 계산했고 방향에 대한 판단은 담지 않았습니다. 정성 압력(B)·통합 전망(C)은 검증 전이라 반영하지 않습니다.
        </p>
      </Section>}

      {tab === "s2" && <Section id="s2" no="02" title="압력·뉴스" sub="뉴스가 환율을 미는 방향(실험) · 통계 압력 지수(FPI) · 시장 사건">
        <TrendLines snap={D.snapshots} fpi={D.fpi} asOf={histMode ? entry.d : null} />
        <News N={D.news} R={D.reports} H={L.horizons["30"]} spot={L.spot} refDate={L.base_date} asOf={histMode ? entry.d : null} />
        <h3 className="pt-2 text-xl font-extrabold">통계로 본 압력 (FPI)</h3>
        <Pressure P={D.fpi} asOf={histMode ? entry.d : null} S={D.series} />
      </Section>}

      {tab === "s7" && <Section id="s7" no="03" title="FX VOLATILITY — 원화는 얼마나 흔들리고 있나" sub="일중 고가·저가로 본 실현 변동성 · FXVI · 장벽 돌파 확률 보정">
        {D.vol ? (histMode ? <div className="card p-4 text-sm leading-relaxed">과거 날짜({entry.d})를 선택한 상태에서는 변동성 탭의 상세 차트를 제공하지 않습니다. 이 탭은 최신 자료(관측 기준일 {D.vol.asof})로만 계산돼 있어, 최신 값을 과거인 것처럼 보여 주지 않기 위해서입니다. 위의 FXVI 카드에는 해당 날짜의 값(최근 3년 이내일 때만)이 표시됩니다. 최신으로 돌아가면 표시됩니다.</div> : <Volatility V={D.vol} />) : <div className="card p-4 text-sm">변동성 자료를 준비 중입니다. 다음 자동 갱신 후 표시됩니다.</div>}
      </Section>}
      {tab === "s3" && <Section id="s3" no="04" title="원화 동조화 레이더" sub="원화는 최근 엔화·위안화·대만 달러 중 어느 통화와 가장 밀접하게 움직였나">
        <Radar R={D.radar} asOf={histMode ? entry.d : null} />
      </Section>}

      

      {tab === "s5" && <Section id="s5" no="05" title="예측 성적표" sub="FX SCORECARD — 이 서비스의 전망은 랜덤워크보다 실제로 정확한가">
        <Scorecard S={D.scorecard} base={L.base_date} LV={D.live} />
      </Section>}

      {tab === "s6" && <Section id="s6" no="06" title="방법론" sub="원시자료 · 계산식 · 한계 · 변경 이력">
        <Methodology meta={M} F={D.features} L={L} />
      </Section>}

      <footer className="mt-12 border-t pt-4 text-[12px] leading-relaxed" style={{ borderColor: "var(--line)", color: "var(--ink-3)" }}>
        최종 갱신 {M.updated_at.replace("T", " ").slice(0, 16)} KST · 원·달러 기준 {L.base_date}(ECOS) · Yahoo {M.latest_obs["yahoo:USDKRW"]} · {M.version}<br />
        <p className="mt-2">면책: 이 사이트의 확률·전망은 공개 금리와 언론 보도를 바탕으로 한 모형 추정치이며, 투자 자문이나 특정 금융상품의 매수·매도 권유가 아닙니다. 수치의 정확성·완전성·적시성을 보장하지 않습니다. 기관 전망과 발언은 보도 인용이라 원문과 다를 수 있습니다. 이 정보를 이용하거나 해석해 내린 판단과 그 결과의 책임은 전적으로 이용자에게 있으며, 운영자는 이로 인해 생긴 손해에 책임지지 않습니다.</p>
        <p className="mt-2">© 2026 <a href="https://databrew.co.kr/" target="_blank" rel="noopener" className="underline">databrew</a> · 이 사이트에는 추후 광고가 게재될 수 있습니다.</p>
      </footer>
    </div>
  );
}
