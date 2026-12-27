// No network access. Exercise the actual public counter in a VM with recorded requests.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const script = fs.readFileSync(path.resolve(__dirname, '../web/public/fx-visits.js'),'utf8');
const root = 'https://fx.databrew.co.kr';
const api = 'https://countapi.mileshilliard.com/api/v1/';
const prefix = 'raspos_databrew_project_fx';
function site() {
  const state = new Map(), requests = [], locked = [];
  let now = Date.parse('2026-12-25T14:59:45Z');
  const localStorage = {
    getItem: k => state.get(k) ?? null,
    setItem: (k,v) => state.set(k,v)
  };
  const view = async (route='/', opt={}) => {
    const row = {dataset:{},style:{},setAttribute(){}};
    const listeners={};
    const window = {addEventListener(n,f){listeners[n]=f}};
    window.top = window;
    let shown = false;
    const context = {
      navigator:{userAgent:'Test fixture',locks:{request(key,run){locked.push(key);return run();}},...opt.navigator},
      window, location:new URL(route,root),URLSearchParams,
      Date:class extends Date { static now(){return now;} },
      sessionStorage:{getItem(){return opt.debug?'1':null;}},localStorage,AbortController,setTimeout,clearTimeout,
      document:{
        querySelector:()=>shown ? row:null,cookie:opt.cookie||'',
        visibilityState:opt.hidden?'hidden':'visible',
        addEventListener(n,f){listeners[n]=f;},createElement(){return row;},
        body:{appendChild(){shown=true;}}
      },
      fetch:async(url,options)=>{
        requests.push({url,...options});
        const key=url.split('/').at(-1);
        const hit=url.startsWith(api+'hit/');
        if(!hit && opt.pause)await opt.pause(key);
        if(!hit && opt.interrupt==='online')context.navigator.onLine=false;
        if(!hit && opt.interrupt==='visibilitychange')context.document.visibilityState='hidden';
        if(opt.reject)context.document.cookie='databrew_analytics_consent=denied';
        if(opt.fail||(!hit&&opt.failRead===key)||hit&&(opt.lost===true||opt.lost===key))throw Error('unavailable');
        if(opt.fresh&&!hit)return {ok:false,status:404,json:async()=>({error:'Key not found'})};
        if(opt.missing||opt.rateLimit)return {ok:false,status:opt.rateLimit?429:404,json:async()=>({error:'failed'})};
        return {ok:true,status:200,json:async()=>({key,value:hit&&opt.invalidHit?'?':opt.value??0})};
      }
    };
    vm.runInNewContext(script,context);
    vm.runInNewContext(script,context);
    await new Promise(done=>setImmediate(done));
    row.event=async name=>listeners[name]({type:name});
    row.visible=value=>{context.document.visibilityState=value?'visible':'hidden'};
    row.online=value=>{context.navigator.onLine=value;};
    return row;
  };
  return {view,requests,locked,localStorage,nextDay:()=>{now+=20000;}};
}
test('both FX pages have one shared counter and the consent SDK',()=>{
  for(const page of ['index.html','public/rates.html']){
    const html=fs.readFileSync(path.resolve(__dirname,'../web/',page),'utf8');
    for(const token of ['fx-visits.js','databrew-analytics.js'])assert.equal(html.split(token).length,2);
    assert(!html.includes('countapi.mileshilliard.com'));
  }
  assert(!script.includes('api/public/visits'));
});
const keys=[prefix+'_d_20261225',prefix+'_total_v1'];
const hits = requests=>requests.filter(x=>x.url.startsWith(api+'hit/')).map(x=>x.url.split('/').at(-1));
const counted=prefix+'_counted_v1';
test('daily and lifetime confirmations share the existing KST marker across both pages',async()=>{
  const {requests,locked,localStorage,view,nextDay}=site();
  const home=await view('/?utm_source=test');
  assert.equal(home.hidden,false);
  assert.match(home.textContent,/오늘 방문 0/);
  assert.equal(localStorage.getItem(counted),'20261225');
  await view('/rates.html');
  nextDay();
  await view('/rates.html');
  assert.deepEqual(hits(requests),[...keys,prefix+'_d_20261226',keys[1]]);
  assert.deepEqual(locked,Array(3).fill(counted));
  assert.equal(localStorage.getItem(counted),'20261226');
  for(const r of requests){
    assert.equal(r.credentials,'omit');
    assert.equal(r.referrerPolicy,'no-referrer');
    assert.equal(r.redirect,'error');
    assert(!r.body);
  }
});
test('existing production marker, storage failure, bots and privacy signals never increment',async()=>{
  const {requests,view,localStorage}=site();
  for(const navigator of [{webdriver:true},{userAgent:'Googlebot'},{doNotTrack:'1'},{globalPrivacyControl:true}])await view('/',{navigator});
  localStorage.setItem(prefix+'_counted_v1','20261225');
  await view('/rates.html');
  localStorage.getItem=()=>{throw Error('disabled')};
  await view('/');
  assert.equal(requests.length,12);
  assert(requests.every(r=>r.url.startsWith(api+'get/')));
});
test('admin, denied and QA traffic does not contact the counter',async()=>{
  const {requests,view}=site();
  await view('/',{cookie:'x=1; databrew_analytics_admin=1'});
  await view('/',{cookie:'databrew_analytics_consent=denied'});
  await view('/rates.html',{debug:true});
  for(const arg of ['databrew_debug=1','debug=1','qa=1','debug_mode=1','preview=1'])await view('/?'+arg);
  await view('/studio/');await view('https://preview.invalid/');await view('/',{hidden:true});
  assert.equal(requests.length,0);
});
test('QA flags from the hub and tag manager are excluded by key on both routes',async()=>{
  const {requests,view}=site();
  for(const route of ['/','/rates.html']) {
    for(const flag of ['databrew_qa=1','gtm_debug=1','GTM_DEBUG','DataBrew_QA=true','%67tm_debug=1','QA'])
      await view(route+'?utm_source=control&'+flag);
  }
  assert.equal(requests.length,0);
  await view('/rates.html?utm_source=gtm_debug&debugger=1');
  assert.deepEqual(hits(requests),keys);
});
test('an offline load sends nothing and reconnect can count once in the same tab',async()=>{
  const {requests,view,localStorage}=site();
  const row=await view('/',{navigator:{onLine:false}});
  assert.equal(requests.length,0);
  assert.equal(localStorage.getItem(counted),null);
  row.online(true);
  await row.event('online');
  assert.deepEqual(hits(requests),keys);
  assert.equal(localStorage.getItem(counted),'20261225');
  await view('/rates.html');
  assert.deepEqual(hits(requests),keys);
});
test('first preflight network failure leaves no marker and recovers on online',async()=>{
  const {requests,view,localStorage}=site();
  const opt={fail:true};
  const row=await view('/',opt);
  assert(row.hidden);
  assert.equal(localStorage.getItem(counted),null);
  assert.deepEqual(hits(requests),[]);
  opt.fail=false;
  await row.event('online');
  await row.event('online');
  assert.deepEqual(hits(requests),keys);
  assert.equal(localStorage.getItem(counted),'20261225');
});
test('only a genuine key-not-found GET permits first creation; decimal string counts are supported',async()=>{
  const {requests,view,localStorage}=site();
  const row=await view('/',{fresh:true,value:'12'});
  assert.deepEqual(hits(requests),keys);
  assert.match(row.textContent,/오늘 방문 12/);
  assert.equal(localStorage.getItem(counted),'20261225');
  const next=await view('/',{fresh:true});
  assert(next.hidden);
  assert.deepEqual(hits(requests),keys);
});
test('failed daily preflight only retries the unsent daily increment',async()=>{
  const {requests,view,localStorage}=site();
  await view('/',{failRead:keys[0]});
  assert.deepEqual(hits(requests),[keys[1]]);
  assert.equal(localStorage.getItem(counted),null);
  await view('/rates.html');
  assert.deepEqual(hits(requests),[keys[1],keys[0]]);
  assert.equal(localStorage.getItem(counted),'20261225');
});
test('lost increment responses never count as confirmation and cannot repeat',async()=>{
  for(const opt of [{lost:true},{lost:keys[0]},{lost:keys[1]},{invalidHit:true}]){
    const {requests,view,localStorage,nextDay}=site();
    await view('/',opt);
    await view('/index.html');
    await view('/rates.html');
    assert.deepEqual(hits(requests),keys);
    assert.equal(localStorage.getItem(counted),null);
    nextDay();
    await view('/');
    assert.equal(localStorage.getItem(counted),'20261226');
  }
});
test('no write after refusal during a read, storage failure, malformed data or throttling',async()=>{
  for(const opt of [{reject:true},{missing:true},{rateLimit:true},{value:-1},{value:'1e3'},{value:'9007199254740992'},{value:''}]){
    const {view,requests}=site();
    assert((await view('/',opt)).hidden);
    assert.deepEqual(hits(requests),[]);
  }
  const {view,requests,localStorage}=site();
  localStorage.setItem=()=>{throw Error('unavailable')};
  await view('/');
  assert.deepEqual(hits(requests),[]);
});
test('two simultaneous tabs without Web Locks share pending claims',async()=>{
  const {requests,view}=site();
  const opt={navigator:{locks:null}};
  await Promise.all([view('/',opt),view('/rates.html',opt)]);
  assert.deepEqual(hits(requests),keys);
});
test('a completed read while hidden or offline can resume within the cooldown',async()=>{
  for(const type of ['visibilitychange','online']){
    const {requests,localStorage,view}=site();
    const opt={interrupt:type};
    const row=await view('/',opt);
    assert.deepEqual(hits(requests),[]);
    assert.equal(localStorage.getItem(counted),null);
    assert.equal(requests.length,2);
    opt.interrupt=null;
    row.online(true);
    row.visible(true);
    await row.event(type);
    assert.deepEqual(hits(requests),keys);
    assert.equal(localStorage.getItem(counted),'20261225');
    await row.event(type);
    assert.equal(requests.length,6);
  }
});
test('a recovery event during the second pending read only sends the deferred key',async()=>{
  let release;
  const {requests,localStorage,view}=site();
  const opt={pause:key=>key===keys[1]?new Promise(done=>{release=done;}):null,interrupt:'online'};
  const row=await view('/',opt);
  assert.deepEqual(hits(requests),[]);
  opt.interrupt=null;
  opt.pause=null;
  row.online(true);
  await row.event('online');
  release();
  await new Promise(done=>setImmediate(done));
  assert.deepEqual(hits(requests),[keys[1],keys[0]]);
  assert.equal(localStorage.getItem(counted),'20261225');
  assert.equal(requests.length,6);
});
test('recovery cannot retry an ambiguous increment or override consent',async()=>{
  const {requests,localStorage,view}=site();
  const opt={interrupt:'online',reject:true};
  const row=await view('/',opt);
  row.online(true);
  await row.event('online');
  assert.deepEqual(hits(requests),[]);
  assert.equal(localStorage.getItem(counted),null);
  const second=site();
  const active=await second.view('/',{lost:true});
  await active.event('visibilitychange');
  await active.event('online');
  assert.deepEqual(hits(second.requests),keys);
  assert.equal(second.requests.length,4);
});
