import test from "node:test";
import assert from "node:assert/strict";
import {gzipSync,gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {packedResponse} from "../src/packed-api.mjs";
const sha=x=>createHash("sha256").update(x).digest("hex");
const req=new Request("https://test.invalid/d/catalog");
function fixture(packCount=1){
  const value={generated:123,ads:{"101":{name:"Минск 🏡"},"102":{price:42}}};
  const raw=Buffer.from(JSON.stringify(value));
  const parts=Array.from({length:16},(_,i)=>gzipSync(raw.subarray(Math.floor(i*raw.length/16),Math.floor((i+1)*raw.length/16))));
  const store=new Map();
  const put=(k,v)=>store.set(k,Buffer.from(JSON.stringify(v)));
  put("partition-mode-v2",{primary:true,format:"packed16-v2"});
  put("status",{last_run:123,quality:"full",partition_storage:"packed16-v2"});
  const packs=[];
  for(let i=0;i<packCount;i++){
    const group=parts.slice(i*16/packCount,(i+1)*16/packCount),body=Buffer.concat(group);
    const key="partition-pack-v2:catalog:a:"+i;
    store.set(key,body);
    packs.push({key,bytes:body.length,sha256:sha(body),parts:group.map(p=>({bytes:p.length,sha256:sha(p)}))});
  }
  put("partition-manifest-v2:catalog",{format:"packed16-v2",name:"catalog",slot:"a",generated:123,raw_sha256:sha(raw),packs});
  const data={async get(k){const b=store.get(k);return b?b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength):null;}};
  return {value,store,put,data};
}
test("single pack: exact reconstructed JSON",async()=>{
  const f=fixture(),r=await packedResponse(f.data,"catalog",req);
  assert.equal(r.status,200);
  assert.equal(r.headers.get("content-encoding"),"gzip");
  assert.deepEqual(JSON.parse(gunzipSync(Buffer.from(await r.arrayBuffer()))),f.value);
});
test("multiple packs: exact streamed JSON",async()=>{
  const f=fixture(2),r=await packedResponse(f.data,"catalog",req);
  assert.deepEqual(JSON.parse(gunzipSync(Buffer.from(await r.arrayBuffer()))),f.value);
});
test("stale generation fails closed",async()=>{
  const f=fixture();f.put("status",{last_run:124,quality:"full"});
  assert.equal((await packedResponse(f.data,"catalog",req)).status,409);
});
test("corruption fails closed",async()=>{
  const f=fixture();f.store.set("partition-pack-v2:catalog:a:0",Buffer.from("broken"));
  assert.equal((await packedResponse(f.data,"catalog",req)).status,503);
});
test("missing activation marker cannot fall back after primary enabled",async()=>{
  const f=fixture();f.store.delete("partition-mode-v2");
  assert.equal((await packedResponse(f.data,"catalog",req)).status,503);
});
test("legacy behavior before activation",async()=>{
  const f=fixture();f.store.delete("partition-mode-v2");f.put("status",{last_run:123});
  assert.equal(await packedResponse(f.data,"catalog",req),null);
});
test("ETag conditional request",async()=>{
  const f=fixture(),r=await packedResponse(f.data,"catalog",req);
  assert.equal((await packedResponse(f.data,"catalog",new Request(req.url,{headers:{"If-None-Match":r.headers.get("etag")}}))).status,304);
});
