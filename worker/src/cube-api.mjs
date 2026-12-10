// Primary monthly cube API. Never return the frozen legacy file as current.
const encoder=new TextEncoder();
const monthKey=(month,slot)=>"cube-month:"+month+(slot?":"+slot:"");
export async function checksum(body){
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",body)),b=>b.toString(16).padStart(2,"0")).join("");
}
async function decode(raw){
  if(!raw)return null;
  return new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
}
export async function manifestBytes(data){
  const raw=await data.get("cube_primary_manifest",{type:"arrayBuffer"});
  if(raw){
    const value=await decode(raw);
    if(value?.primary===true)return raw;
    if(value?.primary!==false)throw Error("Invalid primary marker");
  }
  const status=await decode(await data.get("status",{type:"arrayBuffer"}));
  if(status?.cube_storage==="monthly-primary-v1")throw Error("Primary manifest unavailable");
  return data.get("cube_month_manifest",{type:"arrayBuffer"});
}
export async function readManifest(data){return decode(await manifestBytes(data));}
export async function resolveMonth(data,month,sha,slot){
  if(!/^\d{4}-(0[1-9]|1[0-2])$/.test(month)||! /^[a-f0-9]{64}$/.test(sha||"")||!["","a","b"].includes(slot||""))return null;
  const keys=slot?[monthKey(month,slot)]:[monthKey(month,""),monthKey(month,"a"),monthKey(month,"b")];
  for(const key of keys){
    const body=await data.get(key,{type:"arrayBuffer"});
    if(body&&await checksum(body)===sha)return {key,body};
  }
  return null;
}
async function* interior(raw){
  // The writer uses the canonical {"days":{...}} envelope.
  const prefix=encoder.encode('{"days":{');
  const reader=new Blob([raw]).stream().pipeThrough(new DecompressionStream("gzip")).getReader();
  let matched=0,tail=new Uint8Array(0);
  try{
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      let offset=0;
      while(matched<prefix.length&&offset<value.length){
        if(value[offset++]!==prefix[matched++])throw Error("Invalid month prefix");
      }
      if(offset===value.length)continue;
      const all=new Uint8Array(tail.length+value.length-offset);
      all.set(tail);all.set(value.subarray(offset),tail.length);
      if(all.length>2){yield all.subarray(0,all.length-2);tail=all.slice(-2);}
      else tail=all;
    }
    if(matched!==prefix.length||tail.length!==2||tail[0]!==125||tail[1]!==125)throw Error("Invalid month suffix");
  }finally{reader.releaseLock();}
}
export async function primaryFullResponse(data,manifest){
  const status=await decode(await data.get("status",{type:"arrayBuffer"}));
  if(!status||status.quality==="error"||Number(status.last_run)!==Number(manifest.generated))
    return new Response("History generation not ready",{status:409,headers:{"Cache-Control":"no-store"}});
  const entries=Object.entries(manifest.months||{}).sort(([a],[b])=>a.localeCompare(b));
  if(!entries.length)return new Response("Missing primary history",{status:503});
  async function* chunks(){
    const extra=JSON.stringify(manifest.extra||{});
    yield encoder.encode(extra.slice(0,-1)+(extra==="{}"?"":",")+'"days":{');
    let first=true;
    for(const [month,meta] of entries){
      const slot=meta.key===monthKey(month,"a")?"a":meta.key===monthKey(month,"b")?"b":null;
      if(!slot)throw Error("Invalid primary slot");
      const found=await resolveMonth(data,month,meta.sha256,slot);
      if(!found||found.body.byteLength!==meta.bytes)throw Error("Missing monthly revision");
      if(!first)yield encoder.encode(",");
      first=false;
      yield* interior(found.body);
    }
    yield encoder.encode("}}");
  }
  const iterator=chunks();
  const stream=new ReadableStream({
    async pull(controller){try{const next=await iterator.next();if(next.done)controller.close();else controller.enqueue(next.value);}catch(e){controller.error(e);}},
    async cancel(){await iterator.return();}
  });
  return new Response(stream,{headers:{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","X-Robots-Tag":"noindex","X-Radar-Generation":String(manifest.generated),"X-Radar-Storage":"monthly-primary-v1"}});
}
