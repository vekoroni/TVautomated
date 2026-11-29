// S4 (27 Nov 2026): the renderer shows each governed reading's evidence, escaped.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const context={};vm.createContext(context);
vm.runInContext(fs.readFileSync(require('path').join(__dirname,'..','..','intelligence-lab','static','macro-cycle.js'),'utf8'),context);
const keys=['what_changed','transmission','house_view','wrong_worlds','central_bank_vs_price','forced_flows','confirmation_divergence','etf_book','what_changes_our_mind'];
const n={authority:'ADVISORY_ONLY',narrative_id:'n1',status:'INCOMPLETE_AUTHORED_INPUT',sections:keys.map(k=>({key:k,data:{status:'MISSING'}})),
 governance:{approval_state:'MISSING',evidence_completeness:'LIMITED',evidence_gaps:{policy:'MISSING'}},
 driver_readings:{policy:{state:'SETTING_UNCHANGED',status:'OBSERVED',dimensions:{administered_setting:{lower_pct:3.75,upper_pct:4,changed_on:'2026-10-29'},funding_spreads_bp:{EFFR_minus_IORB:-2},market_rate_momentum:'EASING'}},
  inflation:{state:'ACCELERATING',status:'OBSERVED',dimensions:{measures:{CPILFESL:{direction:'ACCELERATING',three_month_annualised_pct:3.75,prior_three_month_annualised_pct:1.64}},evidence:'PARTIAL_ONE_MEASURE'}},
  growth_labour:{state:'EXPANDING',status:'OBSERVED',dimensions:{score:2,votes:{a:1,b:1},missing_pillars:['continuing_claims','<x>']}}}};
const b={authority:'ADVISORY_ONLY',narrative_id:'n1',status:n.status,narrative:n,narrative_sha256:'h'};
const host={innerHTML:''};context.MacroCycleView.render(host,b);
assert(host.innerHTML.includes('Target 3.75-4% (changed 2026-10-29)'));
assert(host.innerHTML.includes('EFFR_minus_IORB -2 bp'));
assert(host.innerHTML.includes('CPILFESL ACCELERATING (3.75% vs 1.64%)'));
assert(host.innerHTML.includes('Score 2 from 2 pillars; missing continuing_claims'));
assert(host.innerHTML.includes('&lt;x&gt;') && !host.innerHTML.includes('<x>'));
console.log('PASS: governed reading detail shown and escaped');
