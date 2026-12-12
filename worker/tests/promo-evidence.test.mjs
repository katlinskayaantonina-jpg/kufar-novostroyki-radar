import fs from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';
const html=fs.readFileSync(new URL('../src/dashboard.html',import.meta.url),'utf8');
const part=(a,b)=>{const x=html.indexOf(a),y=html.indexOf(b,x+1);assert.ok(x>=0&&y>x,a);return html.slice(x,y)};
const source=part('function promoType(','function adStatusKey(')+part('function promoData(','function vipProbePanel(')+part('function pCurrent(','function pTrend(');
const setup="const CAT=cat,CUBE={days},dayOfTs=t=>new Date((t+10800)*1000).toISOString().slice(0,10),pcfg=()=>({excluded_agents:[],prices:{express:10}}),pAgent=id=>CAT.ads[id]?.pid||\"unknown\",promoCompanyOk=id=>!!CAT.ads[id],esc=s=>String(s??\"\"),fmt=x=>String(x),fmt1=fmt,eur=a=>a.pe,dtLocal=t=>new Date(t*1000).toISOString(),f1x=fmt;";
const build=new Function('cat','days',setup+source+';return {pCurrent,pBadge,ribbonBadge,pAdLine,pPackages,vipIntervalsFor,crownIsVip,promoData,historicalPromoStatus,ribbonOnDay,promoBadges,promoPhase,currentOnSince,observedPromoEvents,displayX13At};');
const t=1795440600,d=86400,h=3600,now=1797075000;
const cat={"generated":1797075000,"ads":{"a":{"act":1,"ls":1797075000,"pp":0,"hl":1,"fh":1795440600,"fv":1795440600,"pid":"A"},"b":{"act":1,"ls":1797075000,"pp":1,"hl":0,"rb":"\"ribbons_promo\"","fv":1796304600,"pid":"B"},"c":{"act":1,"ls":1797075000,"pp":1,"hl":1,"fv":1796995800,"fh":1796995800,"pid":"C"},"d":{"act":1,"ls":1797075000,"rb":"\"ribbons_discount\"","pid":"D"}}},days={"2026-11-23":{"ev":[[1795440600,"a","promo_pp","",1],[1795440600,"a","promo_hl","",1]],"pr":{},"pe":{}},"2026-11-26":{"ev":[[1795699800,"a","promo_pp",1,""]],"pr":{},"pe":{}},"2026-11-27":{"ev":[[1795761000,"a","promo_pp","",1]],"pr":{},"pe":{}},"2026-11-30":{"ev":[[1796020200,"a","promo_pp",1,""],[1796023800,"a","gone","",""],[1796027400,"a","back","",""],[1796031000,"a","promo_pp","",1]],"pr":{},"pe":{}},"2026-12-03":{"ev":[[1796290200,"a","promo_pp",1,""],[1796304600,"b","promo_pp","",1]],"pr":{},"pe":{}},"2026-12-05":{"ev":[[1796477400,"b","promo_rb","","\"ribbons_promo\""]],"pr":{},"pe":{}},"2026-12-11":{"ev":[[1796995800,"c","promo_pp","",1],[1796995800,"c","promo_hl","",1],[1796995800,"d","promo_rb","","\"ribbons_discount\""]],"pr":{},"pe":{}},"2026-12-12":{"ev":[],"pr":{"a":1,"b":2,"c":2},"pe":{"a":{"1":[3,1]},"b":{"2":[5,1]}}}};
const api=build(cat,days),cur=api.pCurrent(),get=id=>cur.find(r=>r.ad_id===id);
test('anonymous regression: three 72-hour crowns, one-hour absence, continuous independent highlight',()=>{assert.equal(get('a').variant,'highlight_unknown');assert.equal(get('a').day_num,19);const v=api.vipIntervalsFor('a');assert.equal(v.length,3);assert.ok(v.every(x=>!api.crownIsVip(x,'a')));assert.equal(api.pPackages().filter(x=>x.ad_id==='a'&&x.package==='x13_unknown').length,3)});
test('any crown starts as provisional X13, fourth day reclassifies entire episode as VIP',()=>{assert.equal(api.promoPhase(true,false,t,t,null,false).variant,'x13');assert.equal(api.promoPhase(true,false,t+3*d,t,null,false).variant,'plain');assert.equal(get('b').variant,'plain');assert.equal(api.historicalPromoStatus('b',"2026-12-03",2),'vip');assert.equal(get('c').variant,'x13');assert.match(api.pBadge(get('c')),/X13 · 1 из 7/);assert.doesNotMatch(api.pBadge(get('c')),/pill2 highlight/)});
test('independent ribbons count in period without fabricating effect counters',()=>{assert.match(api.pAdLine(get('b')),/Акция/);assert.equal(get('d').variant,'ribbon');assert.match(api.pAdLine(get('d')),/Выгодная цена/);assert.match(api.pAdLine(get('d')),/#00c853/);assert.match(api.pAdLine(get('b')),/#ff1744/);const data=api.promoData(["2026-12-12"]);assert.ok(data.promoDaily.some(x=>x.ad_id==='d'&&x.promo_status==='ribbon'));assert.equal(data.effectDaily.reduce((n,r)=>n+r.views,0),8)});

test('later independent highlight is not a tail of an earlier crown',()=>{const events=[[t,'a','promo_pp','',1],[t+3*d,'a','promo_pp',1,''],[t+4*d,'a','promo_hl','',1]];assert.equal(api.displayX13At(events,t+5*d,false,'a'),undefined);const continuous=[events[0],[t,'a','promo_hl','',1],events[1]];assert.ok(api.displayX13At(continuous,t+5*d,false,'a'))});

test('unambiguous badge for each observed phase and grey long highlight',()=>{
 assert.match(api.pBadge(get('a')),/pill2 highlight_unknown/);
 assert.match(api.pBadge(get('a')),/наблюдается 19 дн/);
 const tail=api.promoPhase(false,true,t+3*d,t,t,false,t);
 assert.match(api.pBadge(tail),/X13 · подсветка · 4 из 7/);
 assert.equal((api.pBadge(tail).match(/class="pill2 /g)||[]).length,1);
 const separate=api.promoPhase(false,true,t+3*d,null,null,false,t);
 assert.equal(separate.variant,'highlight');
 assert.match(api.pBadge(separate),/Подсветка · день 4/);
 const independent=api.promoPhase(true,true,t,t,t,false,t,{highlightDay:'2026-11-23'});
 assert.equal((api.pBadge(independent).match(/class="pill2 /g)||[]).length,2);
});
test('all six public Kufar ribbon labels and background colors',()=>{
 const expected=[['ribbons_promo','Акция','#ff1744'],['ribbons_discount','Выгодная цена','#00c853'],['ribbons_gift','Цена снижена','#02bcd4'],['ribbons_bomb','Новое','#7c43ff'],['ribbons_bestseller','Хит продаж','#e040fb'],['ribbons_urgent','Срочно','#ff8f00']];
 for(const [code,label,color] of expected){const html=api.ribbonBadge(JSON.stringify(code));assert.ok(html.includes(label));assert.ok(html.includes(color))}
});
