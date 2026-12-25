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
  if (['preview','debug','databrew_debug','debug_mode','qa','admin'].some(k => query.has(k))) return;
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
  let busy=false,last=0;
  async function read(key, hit) {
    const controller = new AbortController();
    const timer = setTimeout(()=>controller.abort(),7000);
    try {
      const r = await fetch(api+(hit?'hit/':'get/')+encodeURIComponent(key),{cache:'no-store',redirect:'error',credentials:'omit',referrerPolicy:'no-referrer',signal:controller.signal});
      if(!r.ok) return null;
      const data=await r.json();
      return data.key===key && Number.isSafeInteger(data.value)&&data.value>=0 ? data.value : null;
    } catch { return null; } finally {clearTimeout(timer);}
  }
  async function update(){
    if(busy || document.visibilityState!=='visible' || Date.now()-last<30000 || cookieDenied()) return;
    busy=true;
    const d=day();
    const localKey=prefix+'_counted_v1';
    const run=async()=>{
      if(cookieDenied() || document.visibilityState!=='visible') return;
      let hit=false;
      if(canCount()) try {
        if(localStorage.getItem(localKey)!==d){
          localStorage.setItem(localKey,d);
          hit=true;
        }
      } catch {}
      const [today,total]=await Promise.all([read(prefix+'_d_'+d,hit),read(totalKey,hit)]);
      if(cookieDenied() || day()!==d) return;
      if(today!==null && total!==null && total>=today){
        row.textContent='오늘 방문 '+today.toLocaleString('ko-KR')+' · 누적 방문 '+total.toLocaleString('ko-KR');
        row.hidden=false;
      } else if(total!==null){
        row.textContent='누적 방문 '+total.toLocaleString('ko-KR');
        row.hidden=false;
      }
      last=Date.now();
    };
    try { if(navigator.locks) await navigator.locks.request(localKey,run); else await run(); }
    catch {} finally {busy=false;}
  }
  document.addEventListener('visibilitychange',update);
  window.addEventListener('pageshow',update);
  window.addEventListener('online',update);
  update();
})();
