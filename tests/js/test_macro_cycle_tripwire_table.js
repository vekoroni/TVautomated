// S5 (27 Nov 2026): each tripwire shows its series, condition with unit, the measured value with its own date,
// any explicit unit conversion, and an unassessed reason; all escaped.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const context={};vm.createContext(context);
vm.runInContext(fs.readFileSync(require('path').join(__dirname,'..','..','intelligence-lab','static','macro-cycle.js'),'utf8'),context);
const keys=['what_changed','transmission','house_view','wrong_worlds','central_bank_vs_price','forced_flows','confirmation_divergence','etf_book','what_changes_our_mind'];
const n={authority:'ADVISORY_ONLY',narrative_id:'n1',status:'INCOMPLETE_AUTHORED_INPUT',sections:keys.map(k=>({key:k,data:{status:'MISSING'}})),
 governance:{},driver_readings:{},
 tripwire_observations:[
  {call_id:'oas_400bp',origin:'ALERT_V2',status:'NOT_TRIGGERED',identity:'ICE_BOFA_US_HIGH_YIELD_OAS',
   tripwire:{series:'BAMLH0A0HYM2',operator:'GE',level:400,unit:'BASIS_POINTS'},
   measurement:{value:3.72,unit:'PERCENT',observation_date:'2026-11-24'},
   conversion:{from_unit:'PERCENT',to_unit:'BASIS_POINTS',factor:100,value_in_condition_unit:372}},
  {call_id:'oil<70>',origin:'ALERT_V2',status:'UNASSESSED_SOURCE',reason:'MISSING',
   tripwire:{series:'/CL',operator:'GE',level:70,unit:'USD_PER_BARREL'},measurement:{value:null,status:'MISSING'}}]};
const b={authority:'ADVISORY_ONLY',narrative_id:'n1',status:n.status,narrative:n,narrative_sha256:'h'};
const host={innerHTML:''};context.MacroCycleView.render(host,b);
const h=host.innerHTML;
assert(h.includes('BAMLH0A0HYM2 GE 400 BASIS_POINTS'), 'condition with unit');
assert(h.includes('3.72 PERCENT · 2026-11-24'), 'exact measured value with its own date');
assert(h.includes('= 372 BASIS_POINTS (x100)'), 'explicit conversion');
assert(h.includes('UNASSESSED_SOURCE (MISSING)'), 'unassessed reason');
assert(h.includes('oil&lt;70&gt;') && !h.includes('oil<70>'), 'escaped');
console.log('PASS: typed tripwire table shown and escaped');
