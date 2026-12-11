import page from "./dashboard.html";
import { packedResponse } from "./packed-api.mjs";
import {manifestBytes,readManifest,resolveMonth,primaryFullResponse} from "./cube-api.mjs";
import { freshnessState, readLastRun, watchdogAlive } from "./health.mjs";
import { runCollectionSlot } from "./recovery.mjs";

const DATA_KEYS = new Set(["catalog", "cube", "status", "fast"]);
const HEALTH_HEADERS = {
  "Content-Type": "application/json; charset=utf-8",
  "Cache-Control": "no-store",
  "X-Robots-Tag": "noindex, nofollow",
};

function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length || !a.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

const NOT_FOUND = () => new Response("Not found", { status: 404, headers: { "X-Robots-Tag": "noindex", "Cache-Control": "no-store" } });

async function publicHealth(env) {
  const now = Math.floor(Date.now() / 1000);
  try {
    const [lastRun, watchdog] = await Promise.all([
      readLastRun(env),
      env.DATA.get("watchdog", { type: "json" }),
    ]);
    // Only operational timestamps/status; no customer, ad, profile or secret data.
    const freshness = freshnessState(lastRun, now);
    return new Response(JSON.stringify({
      ...freshness,
      checked_at: now,
      watchdog_last_checked: watchdog?.checked_at ?? null,
      watchdog_alive: watchdogAlive(watchdog, now),
    }), { headers: HEALTH_HEADERS });
  } catch (error) {
    console.error("Radar freshness check failed:", String(error));
    return new Response(JSON.stringify({ state:"error", checked_at:now, watchdog_alive:false }),
      { status:503, headers:HEALTH_HEADERS });
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/robots.txt") return new Response("User-agent: *\nDisallow: /\n", { headers: { "Content-Type": "text/plain" } });
    if (url.pathname === "/health" && request.method === "GET") return publicHealth(env);
    if (!same(url.searchParams.get("k") || "", env.RADAR_KEY || "")) return NOT_FOUND();

    if (url.pathname === "/") {
      return new Response(page, {
        headers: {
          "Content-Type": "text/html; charset=utf-8",
          "Cache-Control": "no-store",
          "X-Robots-Tag": "noindex, nofollow",
          "Referrer-Policy": "no-referrer",
          "X-Radar-Storage-Protocol": "monthly-primary-v2",
          "X-Radar-Partition-Protocol": "packed16-v2",
        },
      });
    }
    const m = url.pathname.match(/^\/d\/([a-z]+)$/);
    const month = url.pathname.match(/^\/d\/month\/(\d{4}-(?:0[1-9]|1[0-2]))$/);
    const key = month ? "cube-month:"+month[1] : url.pathname==="/d/months" ? "cube_month_manifest" : m && DATA_KEYS.has(m[1]) ? m[1] : null;
    if (key && request.method==="GET") {
      if(key==="catalog"||key==="fast"){
        const packed=await packedResponse(env.DATA,key,request,url.searchParams.get('partition_preview')==='1');
        if(packed)return packed;
      }
      if(key==="cube"){
        const manifest=await readManifest(env.DATA);
        if(manifest?.primary===true)return primaryFullResponse(env.DATA,manifest);
      }
      const resolved=month?await resolveMonth(env.DATA,month[1],url.searchParams.get("sha"),url.searchParams.get("slot")):null;
      if(month&&!resolved)return new Response("Archive revision mismatch",{status:409,headers:HEALTH_HEADERS});
      const body = month?resolved.body:key==="cube_month_manifest"?await manifestBytes(env.DATA):await env.DATA.get(key, { type: "arrayBuffer" });
      if (!body) return new Response("{}", { status: 404, headers: { "Content-Type": "application/json" } });
      // Revalidate the exact stored payload; never share the protected data publicly.
      const headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Content-Encoding": "gzip",
        "Cache-Control": "no-store",
        "X-Robots-Tag": "noindex",
      };
      if (key !== "status" && request.method === "GET") {
        const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", body));
        const etag = '"' + Array.from(hash, b => b.toString(16).padStart(2, "0")).join("") + '"';
        if(month && url.searchParams.get("sha")!==etag.slice(1,-1)) return new Response("Archive revision mismatch", {status:409,headers:HEALTH_HEADERS});
        headers.ETag = etag;
        headers["Cache-Control"] = "private, no-cache";
        const matches = (request.headers.get("If-None-Match") || "").split(",")
          .some(tag => tag.trim() === "*" || tag.trim().replace(/^W\//, "") === etag);
        if (matches) return new Response(null, { status: 304, headers: {
          "ETag": etag, "Cache-Control": headers["Cache-Control"], "X-Robots-Tag": "noindex",
        } });
      }
      return new Response(body, { encodeBody: "manual", headers });
    }
    return NOT_FOUND();
  },

  async scheduled(controller, env) {
    const now = Math.floor(Date.now() / 1000);
    let state = "error", lastRun = null;
    try {
      lastRun = await readLastRun(env);
      state = freshnessState(lastRun, now).state;
    } catch (error) {
      console.error("Watchdog could not read radar status:", String(error));
    }
    let recovery;
    try {
      recovery = await runCollectionSlot(controller.scheduledTime, env.GITHUB_ACTIONS_TOKEN);
    } catch (error) {
      recovery = "error";
      console.error("Radar scheduled dispatch failed:", String(error));
    }
    await env.DATA.put("watchdog", JSON.stringify({
      checked_at: now, state, last_run: lastRun, recovery,
    }), { expirationTtl: 2 * 24 * 3600 });
    console.log("radar-watchdog", JSON.stringify({state, checked_at:now, recovery}));
  },
};
