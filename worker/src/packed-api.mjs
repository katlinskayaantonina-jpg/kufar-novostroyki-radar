// Read verified packed gzip members without inflating the entire catalog in the Worker.
import {checksum} from "./cube-api.mjs";
const FORMAT="packed16-v2";
const LIMIT=12*1024*1024;
const NAMES=new Set(["catalog","fast"]);
const OPTIONS={type:"arrayBuffer"};
async function decode(raw){
  if(!raw)return null;
  const bytes=new Uint8Array(raw);
  if(bytes[0]===31&&bytes[1]===139)
    return new Response(new Response(raw).body.pipeThrough(new DecompressionStream("gzip"))).json();
  return JSON.parse(new TextDecoder().decode(raw));
}
const fail=(msg,status=503)=>new Response(msg,{status,headers:{"Cache-Control":"no-store","X-Robots-Tag":"noindex"}});
export async function packedResponse(data,name,request,preview=false){
  if(!NAMES.has(name))return null;
  const mode=await decode(await data.get("partition-mode-v2",OPTIONS));
  if(!mode||(mode.primary===false&&mode.format===FORMAT)){
    const status=await decode(await data.get("status",OPTIONS));
    if(status?.partition_storage===FORMAT)return fail("Primary partition marker unavailable");
    if(!preview)return null;
  }else if(mode.primary!==true||mode.format!==FORMAT)return fail("Invalid primary partition marker");
  const m=await decode(await data.get("partition-manifest-v2:"+name,OPTIONS));
  if(!m||m.format!==FORMAT||m.name!==name||!["a","b"].includes(m.slot)||
      !Array.isArray(m.packs)||m.packs.length<1||m.packs.length>4||
      !/^[a-f0-9]{64}$/.test(m.raw_sha256||""))return fail("Invalid primary partition manifest");
  let parts=0;
  for(let i=0;i<m.packs.length;i++){
    const p=m.packs[i];
    if(p.key!=="partition-pack-v2:"+name+":"+m.slot+":"+i||
       !Number.isInteger(p.bytes)||p.bytes<=0||p.bytes>LIMIT||
       !/^[a-f0-9]{64}$/.test(p.sha256||"")||!Array.isArray(p.parts)||
       p.parts.some(x=>!Number.isInteger(x.bytes)||x.bytes<=0||!/^[a-f0-9]{64}$/.test(x.sha256||""))||
       p.parts.reduce((n,x)=>n+x.bytes,0)!==p.bytes)return fail("Invalid pack inventory");
    parts+=p.parts.length;
  }
  if(parts!==16)return fail("Incomplete logical parts");
  const status=await decode(await data.get("status",OPTIONS));
  if(!status||status.quality==="error"||Number(m.generated)>Number(status.last_run)||
      (name==="catalog"&&Number(m.generated)!==Number(status.last_run)))return fail("Dataset generation not ready",409);
  const etag='"'+m.raw_sha256+'"';
  const headers={"Content-Type":"application/json; charset=utf-8",
    "Cache-Control":"private, no-cache","X-Robots-Tag":"noindex","ETag":etag,
    "X-Radar-Generation":String(m.generated),"X-Radar-Storage":FORMAT};
  if((request.headers.get("If-None-Match")||"").split(",").some(t=>t.trim()==="*"||t.trim().replace(/^W\//,"")===etag))
    return new Response(null,{status:304,headers:{"ETag":etag,"Cache-Control":"private, no-cache","X-Robots-Tag":"noindex"}});
  async function getPack(p){
    const body=await data.get(p.key,OPTIONS);
    if(!body||body.byteLength!==p.bytes||await checksum(body)!==p.sha256)throw Error("Missing or damaged pack");
    return new Uint8Array(body);
  }
  let first;
  try{first=await getPack(m.packs[0]);}catch{return fail("Missing or damaged pack");}
  // Deliver one ordinary JSON stream. Browsers do not all decode concatenated
  // gzip members consistently. Decompress each verified member separately.
  async function* chunks(){
    for(let i=0;i<m.packs.length;i++){
      const pack=m.packs[i],bytes=i===0?first:await getPack(pack);
      let offset=0;
      for(const part of pack.parts){
        const member=bytes.subarray(offset,offset+part.bytes);offset+=part.bytes;
        const reader=new Blob([member]).stream().pipeThrough(new DecompressionStream("gzip")).getReader();
        try{for(;;){const r=await reader.read();if(r.done)break;yield r.value;}}
        finally{reader.releaseLock();}
      }
    }
  }
  const iterator=chunks();
  const stream=new ReadableStream({
    async pull(controller){try{const next=await iterator.next();if(next.done)controller.close();else controller.enqueue(next.value);}catch(e){controller.error(e);}},
    async cancel(){await iterator.return();}
  });
  return new Response(stream,{headers});
}
