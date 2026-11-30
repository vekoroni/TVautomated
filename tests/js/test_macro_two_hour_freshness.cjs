const fs=require('fs'), vm=require('vm'), assert=require('assert');
const path=require('path');
const html=fs.readFileSync(path.join(__dirname,'../../macro_board/board_template.html'),'utf8');
const code=html.slice(html.indexOf('function sourceFreshnessAtRead'),html.indexOf('const $ =',html.indexOf('function sourceFreshnessAtRead')));
const context={Intl,Date,Number};vm.createContext(context);vm.runInContext(code,context);
for(const hour of ['12','16','22']){
 const now=Date.parse('2026-11-30T'+hour+':00:00Z');
 assert(context.sourceFreshnessWindow(now));
 for(const [seconds,status] of [[7199,'FRESH'],[7200,'FRESH'],[7201,'STALE'],[-1,'FUTURE_TIMESTAMP']]){
  const s={status:'FRESH',as_of:new Date(now-seconds*1000).toISOString(),value:42};
  const before=JSON.stringify(s), out=context.sourceFreshnessAtRead(s,now);
  assert.equal(out.status,status);assert.equal(out.value,42);assert.equal(JSON.stringify(s),before);
 }
 assert.equal(context.sourceFreshnessAtRead({status:'FRESH',as_of:'2026-11-30'},now).status,'UNKNOWN');
 assert.equal(context.sourceFreshnessAtRead({status:'INVALID',as_of:new Date(now).toISOString()},now).status,'INVALID');
}
assert(!context.sourceFreshnessWindow(Date.parse('2026-11-29T16:00:00Z')));
console.log('PASS: browser source labels, 2h boundaries in all three segments, invalid/missing clocks, immutable raw values');
