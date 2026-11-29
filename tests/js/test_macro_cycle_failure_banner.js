// S1.1 (ACK Q2 27 Nov 2026): a failed advisory cycle is shown on the board, escaped, and never as a narrative.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const context={};vm.createContext(context);
vm.runInContext(fs.readFileSync(require('path').join(__dirname,'..','..','intelligence-lab','static','macro-cycle.js'),'utf8'),context);
const host={innerHTML:''};
const failure={kind:'MACRO_CYCLE_FAILURE',status:'FAILED',authority:'ADVISORY_ONLY',failed_at_utc:'2026-11-26T11:35:33Z',
  error_type:'ValueError',reason:'Changed authored call <script>x</script>',last_committed_publication_id:'a'.repeat(64)};
context.MacroCycleView.render(host,failure);
assert(host.innerHTML.includes('FAILED'));
assert(host.innerHTML.includes('a'.repeat(64)));
assert(host.innerHTML.includes('&lt;script&gt;'),'reason must be escaped');
assert(!host.innerHTML.includes('<script>'));
assert(host.innerHTML.includes('ADVISORY ONLY'));
const forged=Object.assign({},failure,{narrative:{sections:[]}});
assert.throws(()=>context.MacroCycleView.render(host,forged));
const notAdvisory=Object.assign({},failure,{authority:'EXECUTION'});
assert.throws(()=>context.MacroCycleView.render(host,notAdvisory));
context.MacroCycleView.render(host,null);assert(host.innerHTML.includes('No canonical narrative'));
console.log('PASS: failure banner shown, escaped, advisory-only, never a narrative');
