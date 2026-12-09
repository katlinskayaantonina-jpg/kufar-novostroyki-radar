// Открывает настоящий дашборд в браузере и сообщает только ошибки и количество строк/цифры KPI.
const { chromium } = require('playwright');
(async () => {
  const url = process.env.URL;
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1280, height: 900 } });
  const errs = [];
  p.on('pageerror', e => errs.push(e.message));
  p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  await p.goto(url, { waitUntil: 'networkidle' });
  await p.waitForTimeout(1500);
  const out = { status: await p.textContent('#status') };
  const classifier = await p.evaluate(() => ({vip:promoType(1,0), vipWithHighlight:promoType(1,1), highlight:promoType(0,1)}));
  out.vip_classifier = classifier;
  if (classifier.vip !== 'vip' || classifier.vipWithHighlight !== 'vip' || classifier.highlight !== 'highlight') errs.push('Generic VIP promotion classifier mismatch');
  const evidenceProbe = await p.evaluate(() => {
    const s=1000000,d=86400;
    const ev=[[s,"a","promo_hl","",1],[s,"a","promo_pp","",1],[s+3*d,"a","promo_pp",1,""]];
    const w=x13WindowsFrom(ev)[0];
    const sample=(pp,hl,day,v,x,bump=false)=>promoPhase(pp,hl,s+(day-1)*d,v,x,bump)?.variant;
    const badgeText=x=>pBadge(x).replace(/<\/span>/g," ").replace(/<[^>]*>/g,"").replace(/\s+/g," ").trim();
    const day15State=promoPhase(true,false,s+14*d,s,null,false);
    const day30State=promoPhase(true,false,s+29*d,s,null,false);
    return {plain:sample(true,false,1,s,null),day14:sample(true,false,14,s,null),
      day15:sample(true,false,15,s,null),day31:sample(true,false,31,s,null),
      day14Badge:badgeText(promoPhase(true,false,s+13*d,s,null,false)),
      day15Badge:badgeText(day15State),day30Badge:badgeText(day30State),
      x13:sample(true,true,2,s,w.start),tail:sample(false,true,5,null,w.start),
      highlight:sample(false,true,5,null,undefined),bump:sample(false,false,1,null,null,true),
      newCombo:promoPhase(true,true,s,undefined,undefined,false,undefined).variant,
      longCombo:promoPhase(true,true,s+3*d,s,s,false,s).variant,
      firstHighlight:badgeText(promoPhase(false,true,s,null,null,false,s)),
      sameGreen:getComputedStyle(Object.assign(document.createElement("span"),{})).color!==undefined && (()=>{const box=document.createElement("div");box.innerHTML=pBadge(promoPhase(true,true,s,s,s,false,s))+pBadge(promoPhase(false,true,s+4*d,null,s,false,s));document.body.appendChild(box);const colors=[...box.children].map(el=>getComputedStyle(el).backgroundColor);box.remove();return colors[0]===colors[1]})(),
      expired:sample(false,true,8,null,w.start),phaseDay:promoPhase(false,true,s+4*d,null,w.start,false).day_num,
      falsePrices:pPackages().filter(x=>x.package==="vip30"||x.package.endsWith("_unknown")&&x.price!==null).length};
  });
  out.vip_evidence_probe = evidenceProbe;
  const promoLabelProbe = await p.evaluate(() => {
    const source = document.documentElement.innerHTML;
    return {
      oldVipColor: source.includes("VIP + цвет") || source.includes("VIP и цвет") || source.includes("VIP без цвета"),
      x13Label: source.includes("X13 (предп.)"),
      highlightHeader: source.includes("<th>Подсветка</th>"),
      crownAndHighlight: source.includes("корона и подсветка")
    };
  });
  out.promo_label_probe = promoLabelProbe;
  if (promoLabelProbe.oldVipColor || !promoLabelProbe.x13Label || !promoLabelProbe.highlightHeader || !promoLabelProbe.crownAndHighlight) errs.push("Promotion label regression: " + JSON.stringify(promoLabelProbe));
  const expected={plain:"plain",day14:"plain",day15:"vip30",day31:"plain",day14Badge:"👑 VIP · день 14",day15Badge:"👑 VIP · день 15",day30Badge:"👑 VIP · день 30",x13:"x13",tail:"x13tail",highlight:"highlight",bump:"bump",expired:"highlight",phaseDay:5,falsePrices:0,newCombo:"x13",longCombo:"vip_highlight",firstHighlight:"Подсветка · день 1",sameGreen:true};
  if(Object.keys(expected).some(k=>evidenceProbe[k]!==expected[k]))errs.push("Promotion phase regression: "+JSON.stringify(evidenceProbe));
  for (const t of ['promo', 'ads', 'employees', 'hours', 'placed', 'organic', 'fast', 'promoted', 'demand']) {
    await p.click(`[data-tab="${t}"]`);
    if(t === 'fast') await p.waitForFunction(() => typeof FAST_READY !== 'undefined' && FAST_READY, undefined, {timeout: 60000});
    await p.waitForTimeout(400);
    out[t] = await p.evaluate(() => ({
      kpis: [...document.querySelectorAll('.kpi .v')].map(e => e.textContent).slice(0, 7).join(' | '),
      rows: document.querySelectorAll('tbody tr').length, cards: document.querySelectorAll('.acard').length, h3: [...document.querySelectorAll('h3.sec')].map(e => e.textContent).join(' / ').slice(0, 200),
      bars: document.querySelectorAll('svg path').length,
    }));
  }
  for (const per of ['today', '30', 'all']) {
    await p.click(`[data-period="${per}"]`); await p.click('[data-tab="employees"]'); await p.waitForTimeout(300);
    out['period_' + per] = await p.evaluate(() => [...document.querySelectorAll('.kpi .v')].map(e => e.textContent).slice(0, 3).join(' | '));
  }
  await p.click('[data-tab="ads"]'); await p.waitForTimeout(400);
  const adStatusProbe = await p.evaluate(() => {
    const choose = value => {
      const s = document.querySelector('[data-adstatus]');
      if (!s) return false;
      s.value = value;
      s.dispatchEvent(new Event('change', {bubbles:true}));
      return true;
    };
    if (!choose('active')) return {missingFilter:true};
    const active = [...document.querySelectorAll('.acard')];
    const activeOK = active.every(c => c.querySelector('.badge.status-active') && !c.querySelector('.badge.status-removed') && !c.classList.contains('acard-removed'));
    if (!choose('checking')) return {missingFilter:true};
    const checking = [...document.querySelectorAll('.acard')];
    const checkingOK = checking.every(c => c.querySelector('.badge.status-checking') && !c.querySelector('.badge.status-active') && !c.classList.contains('acard-removed'));
    if (!choose('removed')) return {missingFilter:true};
    const removed = [...document.querySelectorAll('.acard')];
    const removedOK = removed.every(c => c.querySelector('.badge.status-removed') && !c.querySelector('.badge.status-active') && c.classList.contains('acard-removed') && getComputedStyle(c).borderTopColor === 'rgb(213, 44, 66)' && getComputedStyle(c).borderTopWidth === '3px');
    if (!choose('all')) return {missingFilter:true};
    const all = [...document.querySelectorAll('.acard')];
    const allHaveStatus = all.every(c => c.querySelector('.badge.status-active,.badge.status-removed,.badge.status-unknown,.badge.status-checking'));
    return {activeCount:active.length,activeOK,checkingCount:checking.length,checkingOK,removedCount:removed.length,removedOK,allCount:all.length,allHaveStatus};
  });
  out.ad_status_probe = adStatusProbe;
  if (adStatusProbe.missingFilter || !adStatusProbe.activeCount || !adStatusProbe.removedCount || !adStatusProbe.activeOK || !adStatusProbe.checkingOK || !adStatusProbe.removedOK || !adStatusProbe.allHaveStatus) {
    errs.push('Ad status filter/badge regression: ' + JSON.stringify(adStatusProbe));
  }
  console.log(`::notice title=ui::${JSON.stringify(out)}`);
  const pk = await p.evaluate(() => { try { const m = {}; for (const x of pPackages()) { const r = m[x.agent] || (m[x.agent] = {vip_unknown: 0, x13_unknown: 0, vip30: 0, turbo: 0, express: 0, repeat: 0, before: 0}); r[x.package]++; if (x.before) r.before++; } const ads = {}; for (const x of pPackages()) ads[x.ad_id] = (ads[x.ad_id] || 0) + 1; for (const [id, n] of Object.entries(ads)) if (n > 1) { const ag = pAgent(id); m[ag].repeat += n - 1; } return m; } catch (e) { return String(e); } });
  const eff = await p.evaluate(() => { try { const days = Object.keys(CUBE.days).sort(); const P = promoData(days); const want = ["Барашенко","Борискин","Довгун","Хатков"];
    const rows = pEfficiency(P, days).filter(r => want.some(w => r.agent.includes(w))).map(r => ({a: r.agent, vUnknown: r.vipUnknown, x13: r.x13Unknown, v30: r.vip30, t: r.turbo, e: r.express, b: r.bumps, paid: Math.round(r.paid*10)/10, worked: Math.round(r.worked*10)/10, v: r.views, ph: r.phones, rp: r.rubPhone == null ? null : Math.round(r.rubPhone*100)/100}));
    const all = pPackages().filter(x => want.some(w => x.agent.includes(w))); const pre = {}; for (const x of all) if (x.before) pre[x.agent] = (pre[x.agent]||0) + 1;
    const pd = pAggregate(P); const ad = {}; for (const r of pd) if (want.some(w => r.agent.includes(w))) ad[r.agent] = {adDays: r.adDays, v: r.views, p: r.phones};
    const vip30 = {}, vip = {}, hl = {}; for (const x of P.promoDaily) if (want.some(w => x.agent.includes(w))) { const m = x.promo_status === "vip30" ? vip30 : x.promo_status === "vip" ? vip : hl; m[x.agent] = (m[x.agent]||0) + 1; }
    return {from: days[0], to: days[days.length-1], rows, pre, ad, vip30, vip, hl}; } catch (e) { return String(e); } });
  console.log(`::notice title=eff::${JSON.stringify(eff).slice(0, 1800)}`);
  const dm = await p.evaluate(() => { try { const pid = Object.entries(CAT.profiles).find(([k, v]) => (v.name || "").includes("Спиридонов"))?.[0]; S.emps = new Set(["p:" + pid]); S.period = "today"; S.tab = "ads"; render();
    return {pid, h3: [...document.querySelectorAll("h3.sec")].map(e => e.textContent), cards: [...document.querySelectorAll(".acard")].slice(0, 13).map(e => (e.textContent.match(/Размещено [0-9.: ]+/) || [""])[0].trim())}; } catch (e) { return String(e); } });
  console.log(`::notice title=dmitry::${JSON.stringify(dm).slice(0, 900)}`);
  await p.evaluate(() => document.querySelectorAll('.acard img').forEach(i => { i.loading = 'eager'; }));
  await p.waitForTimeout(6000);
  const im = await p.evaluate(() => { const grid = document.querySelector('.cgrid'); return [...grid.querySelectorAll('.acard')].map(c => { const i = c.querySelector('img'); return i ? (i.complete && i.naturalWidth > 0 ? 'ok' : 'fail:' + i.src.slice(-60)) : 'noimg'; }); });
  console.log(`::notice title=dmitry_img::${JSON.stringify(im).slice(0, 900)}`);
  console.log(`::notice title=packages::${JSON.stringify(pk).slice(0, 900)}`);
  console.log(`::notice title=ui_errors::${JSON.stringify(errs.slice(0, 5))}`);
  await b.close();
})();
