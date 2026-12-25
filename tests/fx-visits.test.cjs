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
    const window = {addEventListener(){}};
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
        addEventListener(){},createElement(){return row;},
        body:{appendChild(){shown=true;}}
      },
      fetch:async(url,options)=>{
        requests.push({url,...options});
        if(opt.fail)throw Error('offline');
        const key=url.split('/').at(-1);
        return {ok:!opt.missing,json:async()=>({key,value:opt.value??0})};
      }
    };
    vm.runInNewContext(script,context);
    vm.runInNewContext(script,context);
    await new Promise(done=>setImmediate(done));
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
test('the same existing keys and lock span both pages and roll over at KST midnight',async()=>{
  const {requests,locked,localStorage,view,nextDay}=site();
  const home=await view('/?utm_source=test');
  assert.equal(home.hidden,false);
  assert.match(home.textContent,/오늘 방문 0/);
  await view('/rates.html');
  nextDay();
  await view('/rates.html');
  assert.deepEqual(requests.map(x=>x.url),[
    api+'hit/'+prefix+'_d_20261225',api+'hit/'+prefix+'_total_v1',
    api+'get/'+prefix+'_d_20261225',api+'get/'+prefix+'_total_v1',
    api+'hit/'+prefix+'_d_20261226',api+'hit/'+prefix+'_total_v1'
  ]);
  assert.deepEqual(locked,Array(3).fill(prefix+'_counted_v1'));
  assert.equal(localStorage.getItem(prefix+'_counted_v1'),'20261226');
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
test('a failed first response is never retried as a hit and 404 cannot display as zero',async()=>{
  const {requests,view}=site();
  assert((await view('/',{fail:true})).hidden);
  assert((await view('/rates.html',{missing:true})).hidden);
  assert((await view('/',{value:-1})).hidden);
  assert.equal(requests.filter(x=>x.url.startsWith(api+'hit/')).length,2);
});
