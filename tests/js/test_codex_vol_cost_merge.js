/* Display-only Codex merge: preserve existing card content; no quote inference. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../intelligence-lab/static/review-app.js'),'utf8');
const fn=source.split('\n').find(line=>line.startsWith('function volCosts('));
assert.ok(fn);
const context=vm.createContext({missing:x=>x==null||x==='',esc:x=>String(x).replaceAll('<','&lt;'),pairs:rows=>JSON.stringify(rows)});
vm.runInContext(fn,context);
const data={fields:{direction:'CALL',risk_reversal:0,iv_direction_pct:null,iv_median_252:null,iv_median_252_state:'SHORT_HISTORY'},vol_cost_disclosure:{missing_reasons:{iv_direction_pct:'IV_DIRECTION_UNAVAILABLE'},skew:{interpretation:'EQUAL_WING_IV'}}};
const before=JSON.stringify(data),html=context.volCosts(data);
assert.match(html,/Display only/);assert.match(html,/EQUAL_WING_IV/);assert.match(html,/IV_DIRECTION_UNAVAILABLE/);assert.match(html,/SHORT_HISTORY/);
assert.equal(JSON.stringify(data),before);
assert.match(source,/querySelector\('\.card-grid > div:nth-child\(2\)'\)\?\.insertAdjacentHTML\('beforeend',volCosts\(data\)\)/);
console.log('PASS: additive volatility disclosure, explicit missing evidence, zero preserved, no mutation');
