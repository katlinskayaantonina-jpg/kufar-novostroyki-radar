import test from 'node:test';
import assert from 'node:assert/strict';
import {gzipSync} from 'node:zlib';
import {checksum,readManifest,resolveMonth,primaryFullResponse} from '../src/cube-api.mjs';
const zip=x=>Uint8Array.from(gzipSync(JSON.stringify(x))).buffer;
test('exact primary history read, old slot preserved, wrong digest rejected',async()=>{
 const parts={'2026-10':{'2026-10-31':{runs:[1],ev:[[1,'a','new','Минск']]}},'2026-11':{'2026-11-01':{runs:[2],a:{a:[3,4]}}}};
 const data=new Map(),months={};
 for(const [month,days] of Object.entries(parts)){
   const raw=zip({days}),key='cube-month:'+month+':a';
   data.set(key,raw);months[month]={key,sha256:await checksum(raw),bytes:raw.byteLength,days:Object.keys(days).length};
 }
 const m={v:1,primary:true,generated:123,extra:{info:'Минск'},months};
 data.set('status',zip({quality:'full',last_run:123}));
 data.set('cube_month_manifest',zip(m));
 data.set('cube',zip({days:{old:{}}}));
 const kv={get:async k=>data.get(k)||null};
 assert.deepEqual(await readManifest(kv),m);
 assert.equal(await resolveMonth(kv,'2026-10','0'.repeat(64),'a'),null);
 assert.ok(await resolveMonth(kv,'2026-10',months['2026-10'].sha256,''));
 const res=await primaryFullResponse(kv,m);
 assert.equal(res.headers.get('X-Radar-Generation'),'123');
 assert.deepEqual(await res.json(),{info:'Минск',days:Object.assign({},...Object.values(parts))});
 data.set('status',zip({quality:'full',last_run:124}));
 assert.equal((await primaryFullResponse(kv,m)).status,409);
 data.set('status',zip({quality:'full',last_run:123}));
 data.delete(months['2026-10'].key);
 await assert.rejects(async()=> (await primaryFullResponse(kv,m)).json());
});
