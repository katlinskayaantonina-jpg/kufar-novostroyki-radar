import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
test('monthly API is gated by existing secret and verifies expected compressed revision',()=>{
 const s=fs.readFileSync(new URL('../src/index.js',import.meta.url),'utf8');
 assert.ok(s.indexOf('if (!same(url.searchParams.get("k")')<s.indexOf('const month = url.pathname.match'));
 assert.match(s,/cube_month_manifest/);
 assert.match(s,/url.searchParams.get\("sha"\)!==etag.slice\(1,-1\)/);
 assert.match(s,/status:409/);
 assert.match(s,/"Cache-Control"\] = "private, no-cache"/);
});
