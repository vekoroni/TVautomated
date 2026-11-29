// S6.4 (28 Nov 2026): the /SR3 Fed path shows as a labelled MODEL beside the policy reading, or MISSING.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const context={};vm.createContext(context);
vm.runInContext(fs.readFileSync(require('path').join(__dirname,'..','..','intelligence-lab','static','macro-cycle.js'),'utf8'),context);
const keys=['what_changed','transmission','house_view','wrong_worlds','central_bank_vs_price','forced_flows','confirmation_divergence','etf_book','what_changes_our_mind'];
function render(model){
 const n={authority:'ADVISORY_ONLY',narrative_id:'n1',status:'INCOMPLETE_AUTHORED_INPUT',sections:keys.map(k=>({key:k,data:{status:'MISSING'}})),governance:{},
  driver_readings:{policy:{state:'SETTING_UNCHANGED',status:'OBSERVED',dimensions:{administered_setting:{lower_pct:3.75,upper_pct:4},funding_spreads_bp:{},market_rate_momentum:'EASING',fed_path_model:model}}}};
 const host={innerHTML:''};context.MacroCycleView.render(host,{authority:'ADVISORY_ONLY',narrative_id:'n1',status:n.status,narrative:n,narrative_sha256:'h'});return host.innerHTML}
let html=render({status:'MODEL',check:'PREREGISTERED_NOT_RUN',periods:[{contract:'/SR3Z6',reference_start:'2026-12-16',implied_rate_pct:4.265,vs_target_mid_bp:38.5,settlement_date:'2026-11-25'}]});
assert(html.includes('Fed path MODEL (context only, check PREREGISTERED_NOT_RUN)'));
assert(html.includes('/SR3Z6 2026-12-16 4.265% (38.5 bp vs mid)'));
assert(html.includes('settled 2026-11-25'));
html=render({status:'MISSING',reason:'TARGET_RANGE_MISSING',check:'PREREGISTERED_NOT_RUN',periods:[]});
assert(html.includes('MISSING (TARGET_RANGE_MISSING)'));
assert(!render(undefined).includes('Fed path'));
console.log('PASS: Fed path MODEL labelled, MISSING when absent');
