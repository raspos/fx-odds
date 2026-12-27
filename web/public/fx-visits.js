/* databrew public project counter v1 — one browser per KST day. */
(() => {
  'use strict';
  const host = location.hostname;
  if (location.origin !== 'https://fx.databrew.co.kr' || !['/', '/index.html', '/rates.html'].includes(location.pathname)) return;
  const project = host.endsWith('.databrew.co.kr') ? host.slice(0,-15) : '';
  if (!/^[a-z0-9-]+$/.test(project) || project === 'www' ||
      /^\/(?:admin|control|studio|api)(?:\/|$)/i.test(location.pathname) ||
      window.top !== window || document.querySelector('[data-databrew-project-counter]')) return;
  const query = new URLSearchParams(location.search);
  for (const name of query.keys()) {
    if (/^(?:preview|debug|databrew_debug|debug_mode|databrew_qa|gtm_debug|qa|admin)$/i.test(name)) return;
  }
  try { if (sessionStorage.getItem('databrew_analytics_debug') === '1') return; } catch { return; }
  const prefix = 'raspos_databrew_project_' + project.replace(/-/g,'_');
  const totalKey = project === 'governor' ? 'raspos_bok_governor_total_v1' : prefix + '_total_v1';
  const api = 'https://countapi.mileshilliard.com/api/v1/';
  const cookieDenied = () => /(?:^|;\s*)databrew_analytics_(?:admin=1|consent=denied)(?:;|$)/.test(document.cookie);
  const canCount = () => !cookieDenied() && !navigator.webdriver && !navigator.globalPrivacyControl &&
    navigator.doNotTrack !== '1' && window.doNotTrack !== '1' &&
    !/bot|spider|crawler|preview|headless|lighthouse|prerender|playwright|facebookexternalhit|monitor/i.test(navigator.userAgent);
  const row = document.createElement('div');
  row.dataset.databrewProjectCounter = 'v1';
  row.hidden = true;
  row.setAttribute('aria-label','프로젝트 방문 수');
  row.title = '한국 시간 기준 브라우저당 하루 한 번 · 누적은 카운터 집계 시작 이후';
  row.style.cssText = 'box-sizing:border-box;max-width:100%;padding:8px 16px;text-align:center;font:500 12px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums;opacity:.8;color:inherit;overflow-wrap:anywhere';
  document.body.appendChild(row);
  const day = () => new Date(Date.now()+9*3600000).toISOString().slice(0,10).replace(/-/g,'');
  const localKey = prefix+'_counted_v1';
  const dailyMarker = prefix+'_daily_request_v2';
  const totalMarker = prefix+'_total_request_v2';
  const available = () => !cookieDenied() && document.visibilityState==='visible' && navigator.onLine!==false;
  let busy=false, last=0, lastDay='', deferred=false, queued=null;
  async function read(key, hit=false) {
    const controller = new AbortController();
    const timer = setTimeout(()=>controller.abort(),7000);
    try {
      const r = await fetch(api+(hit?'hit/':'get/')+encodeURIComponent(key),{cache:'no-store',redirect:'error',credentials:'omit',referrerPolicy:'no-referrer',signal:controller.signal});
      if(!r.ok && r.status!==404) return {value:null};
      const data=await r.json();
      // A new counter legitimately has no value before its first visit.
      if(!hit && r.status===404 && data.error==='Key not found') return {value:null,ready:true};
      const value=typeof data.value==='string' && /^\d+$/.test(data.value)?Number(data.value):data.value;
      if(r.ok && data.key===key && Number.isSafeInteger(value) && value>=0) return {value,ready:true};
      return {value:null};
    } catch { return {value:null,offline:true}; } finally {clearTimeout(timer);}
  }
  async function sample(key, marker, d) {
    // Check reachability with GET first. A failed read has no side effects,
    // so an online event or a later visit can safely try again.
    const probe = await read(key);
    // An existing GET may finish while the tab is hidden or the device is offline.
    // No increment was dispatched for this key. Let the next recovery event re-check it.
    if(probe.offline || (probe.ready && !available())) deferred=true;
    if(!probe.ready || !available() || !canCount() || day()!==d) return probe.value;
    try {
      // Keep unknown outcomes separate from confirmed visits. CountAPI has
      // no idempotency token: losing a hit response never justifies a replay.
      const state=localStorage.getItem(marker);
      if(localStorage.getItem(localKey)===d || state===d+':pending' || state===d+':ok') return probe.value;
      localStorage.setItem(marker,d+':pending');
    } catch {return probe.value;}
    const result=await read(key,true);
    if(result.value===null) return null;
    try {
      if(day()===d && available() && canCount() && localStorage.getItem(marker)===d+':pending'){
        localStorage.setItem(marker,d+':ok');
        if(localStorage.getItem(dailyMarker)===d+':ok' && localStorage.getItem(totalMarker)===d+':ok')
          localStorage.setItem(localKey,d);
      }
    } catch {}
    return result.value;
  }
  async function update(event){
    const d=day();
    if(!available()) return;
    const resume=event?.type==='online' || event?.type==='visibilitychange';
    if(busy){
      if(resume) queued=event;
      return;
    }
    if(lastDay===d && Date.now()-last<30000 && !(resume && deferred)) return;
    busy=true;
    deferred=false;
    const run=async()=>{
      if(!available() || day()!==d) return;
      const [today,total]=await Promise.all([
        sample(prefix+'_d_'+d,dailyMarker,d),sample(totalKey,totalMarker,d)
      ]);
      if(cookieDenied() || day()!==d) return;
      if(today!==null && total!==null && total>=today){
        row.textContent='오늘 방문 '+today.toLocaleString('ko-KR')+' · 누적 방문 '+total.toLocaleString('ko-KR');
        row.hidden=false;
      } else if(total!==null){
        row.textContent='누적 방문 '+total.toLocaleString('ko-KR');
        row.hidden=false;
      } else {
        row.hidden=true;
      }
      last=Date.now();
      lastDay=d;
    };
    try { if(navigator.locks) await navigator.locks.request(localKey,run); else await run(); }
    catch {} finally {
      busy=false;
      const next=queued;
      queued=null;
      if(next && deferred) void update(next);
    }
  }
  document.addEventListener('visibilitychange',update);
  window.addEventListener('pageshow',update);
  window.addEventListener('online',update);
  update();
})();
