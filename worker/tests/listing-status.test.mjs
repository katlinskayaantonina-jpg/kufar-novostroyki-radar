import fs from 'node:fs';
import assert from 'node:assert/strict';
import {test} from 'node:test';
const html=fs.readFileSync(new URL('../src/dashboard.html',import.meta.url),'utf8');
const statusCode=html.slice(html.indexOf('function adStatusKey('),html.indexOf('function adCard('));
const refreshCode=html.slice(html.indexOf('async function checkForUpdates()'),html.indexOf('// ---------- старт',html.indexOf('async function checkForUpdates()')));
test('status: first absence and stale positive flags are excluded',()=>{
  const {adStatusKey,statusBadge}=new Function('CAT','dtLocal',statusCode+';return {adStatusKey,statusBadge};')({generated:10000},String);
  assert.equal(adStatusKey({act:1,ls:9999}),'active');
  assert.equal(adStatusKey({act:1,ls:9999,miss:1}),'checking');
  assert.equal(adStatusKey({act:1,ls:9999,suspect:1}),'checking');
  assert.equal(adStatusKey({act:1,ls:100}),'checking');
  assert.equal(adStatusKey({act:0,miss:2}),'removed');
  assert.equal(adStatusKey({}),'unknown');
  assert.match(statusBadge({act:1,ls:1}),/status-checking/);
  assert.match(html,/\["checking","Проверяются"\]/);
});
function runner(fetcher){
  const counters={apply:0,render:0,headers:0,save:0,scroll:0};
  const source='let CAT={generated:100}, CUBE={}, STATUS={last_run:100}, usingSavedSnapshot=false, refreshBusy=false, lastRefreshCheck=0, refreshError="";'+refreshCode+';return {checkForUpdates, state:()=>({CAT,STATUS,refreshError}),reset:()=>{lastRefreshCheck=0}};';
  const api=new Function('getJSON','validSnapshot','snapshotStore','applyCatalogData','render','updateInventoryHeader','window','document',source)(
    fetcher, v=>!!v[0]?.ads,async()=>{counters.save++},()=>{counters.apply++},()=>{counters.render++},()=>{counters.headers++},{scrollY:10,scrollTo:()=>counters.scroll++},{hidden:false});
  return {api,counters};
}
test('new complete snapshot updates in place; unchanged status skips big data',async()=>{
  let generation=101, calls=[];
  const {api,counters}=runner(async n=>{calls.push(n);return n==='status'?{last_run:generation,quality:'partial'}:n==='catalog'?{generated:generation,ads:{}}:{};});
  await api.checkForUpdates();
  assert.equal(api.state().CAT.generated,101);
  assert.deepEqual(counters,{apply:1,render:1,headers:1,save:1,scroll:1});
  api.reset();calls=[];await api.checkForUpdates();
  assert.deepEqual(calls,['status']);
  assert.equal(counters.render,1);
});
test('mixed generation or failed collection preserves existing snapshot',async()=>{
  const {api,counters}=runner(async n=>n==='status'?{last_run:101,quality:'partial'}:n==='catalog'?{generated:100,ads:{}}:{});
  await api.checkForUpdates();
  assert.equal(api.state().CAT.generated,100);
  assert.equal(counters.render,0);
  assert.ok(api.state().refreshError);
  const x=runner(async()=>({last_run:102,quality:'error'}));
  await x.api.checkForUpdates();
  assert.equal(x.api.state().CAT.generated,100);
  assert.equal(x.counters.render,0);
});

test('confirmed removed cards use Realt red frame, including own cards and non-ads tabs',()=>{
  const cardCode=html.slice(html.indexOf('function adCard('),html.indexOf('function cardGrid('));
  const card=new Function('CAT','dtLocal','isFast','esc','fmt','fmt1','eur','promoBadges',statusCode+cardCode+';return adCard;')({generated:10000},String,()=>null,String,String,String,()=>100,()=> '');
  const row={id:'123',emp:'Елена Борискина',a:{act:0,ls:9999},placed:1,dv:0,dp:0};
  assert.match(card(row,'organic'),/class="acard own-boriskina acard-removed"/);
  assert.match(card(row,'organic'),/badge status-removed/);
  assert.doesNotMatch(card({...row,a:{act:1,ls:9999}},'ads'),/class="acard [^"]*acard-removed/);
  assert.doesNotMatch(card({...row,a:{act:1,miss:1,ls:9999}},'ads'),/class="acard [^"]*acard-removed/);
  assert.match(html,/\.acard\.acard-removed\{border:3px solid #d52c42!important/);
});
