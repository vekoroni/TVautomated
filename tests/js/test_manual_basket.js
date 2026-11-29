const assert=require('node:assert/strict');
const basket=require('../../intelligence-lab/static/manual-basket.js');
const a={run_id:'R',revision:'v1',row_key:'call'};
assert(basket.same(a,{...a}));
for(const change of [{revision:'v2'},{run_id:'OTHER'},{row_key:'put'}])assert(!basket.same(a,{...a,...change}));
assert.notEqual(basket.identity('a,b','c','d'),basket.identity('a','b,c','d'));
assert.equal(basket.esc('<script>"\''),'&lt;script&gt;&quot;&#39;');
assert.equal(basket.esc('NAN'),'NAN');
console.log('Manual basket identity and escaping tests passed');
