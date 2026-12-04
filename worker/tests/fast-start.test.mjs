import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../src/dashboard.html', import.meta.url), 'utf8');
const script = html.split('<script>')[1].split('</script>')[0]
  .split(/\/\/ ---------- старт\r?\n\(async function\(\)\{/)[0];
const document = { querySelector: () => ({ style:{} }), addEventListener(){} };
const context = vm.createContext({ document, console, URLSearchParams,
  location:{search:''},innerWidth:1000,localStorage:{getItem:()=>null,setItem(){}} });
vm.runInContext(script,context);

const ts = Date.parse('2026-11-20T09:00:00+03:00')/1000;
const ad = { nw:1,c:'et', r:1,t:'Проверка', pe:50000,a:40,act:0,ls:ts+9000,seller:'Тестовый агент' };
const archive = {
 t:ts,a:ad,w:{'1':[50,1,ts+1800],'2':[120,6,ts+6900]},
 points:[[ts+1800,50,1],[ts+6900,120,6]]
};
const late = {
 t:ts+60,a:{...ad,t:'Неполные замеры'},w:{'2':[600,30,ts+60+3600]},
 points:[[ts+60+3600,600,30]]
};
context.fixtures={cat:{generated:ts+23*3600,ads:{},profiles:{},companies:{et:'Этажи'}},
 cube:{days:{'2026-11-20':{a:{},ph:[],vh:[],ev:[],cov:{},runs:[]}}},
 fast:{ads:{'100':archive,'101':late}}};
// Исторический эталон: 12 полных замеров, независимых от выбранного дня.
for(let i=0;i<12;i++){
 const past=ts-(i+1)*86400;
 context.fixtures.fast.ads[String(200+i)]={
   t:past,a:{...ad,t:'Исторический пример'},
   w:{'2':[20+i,1,past+7000]},
   points:[[past+7000,20+i,1]]
 };
}
vm.runInContext('CAT=fixtures.cat;CUBE=fixtures.cube;FAST_DATA=fixtures.fast;S.period="custom";S.from="2026-11-20";S.to="2026-11-20";S.company="all";S.newOnly=false;',context);

test('removed organic ad is retained but incomplete observations are excluded',()=>{
 const rows=vm.runInContext('fsRows()',context);
 assert.equal(rows.length,2);
 assert.equal(rows.find(r=>r.id==='100').complete,true);
 assert.equal(rows.find(r=>r.id==='101').complete,false);
 const output=vm.runInContext('viewFast()',context);
 assert.match(output,/Быстрый старт/);
 assert.match(output,/Проверка/);
 assert.doesNotMatch(output,/<div class="at">Неполные замеры/);
});

test('views and phone openings have separate rankings',()=>{
 const out1=vm.runInContext('viewFast()',context);
 assert.match(out1,/120/);
 vm.runInContext('FS.metric="p"',context);
 const out2=vm.runInContext('viewFast()',context);
 assert.match(out2,/открытий номера/);
 assert.match(out2,/Быстрый старт/);
});

test('archive is loaded only once, concurrent consumers share a request, failed load can retry', async ()=>{
 let count=0;
 context.fetch=async()=>{ count++; if(count===1) throw Error('network'); return {ok:true,json:async()=>({ads:{'100':archive}})}; };
 assert.equal(await vm.runInContext('loadFastData()',context),false);
 assert.equal(vm.runInContext('FAST_ERROR',context),true);
 const p1=vm.runInContext('loadFastData()',context),p2=vm.runInContext('loadFastData()',context);
 assert.equal(p1,p2);
 assert.equal(await p1,true);
 assert.equal(await vm.runInContext('loadFastData()',context),true);
 assert.equal(count,2);
});
test('indexed robot correction preserves first positive hourly record and shared group decrement',()=>{
 context.robotFixture={cat:{ads:{'1':{lt0:1,pid:'p',r:1},'2':{lt0:1,pid:'p',r:'1'},'3':{lt0:1,pid:'p',r:1}}},
 cube:{days:{'2026-11-20':{a:{'1':[3,2],'2':[1,1],'3':[4,3]},ph:[['1',7,0],['1',8,2],['2',8,1],['3',8,1]],vh:[['p',1,8,1],['p','1',8,2]]}}}};
 const actual=vm.runInContext('CAT=robotFixture.cat;CUBE=robotFixture.cube;removeRobot();JSON.stringify(CUBE.days["2026-11-20"])',context);
 assert.deepEqual(JSON.parse(actual),{a:{'1':[2,1],'2':[0,0],'3':[3,2]},ph:[['1',7,0],['1',8,1],['2',8,0],['3',8,0]],vh:[['p',1,8,0],['p','1',8,0]],bot:{'1':1,'2':1,'3':1}});
});
