/* Saved-summary autoload and stale-response safety; no real network. */
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../intelligence-lab/static/short-horizons.js'),'utf8');
function env(fetch){const els=new Map(),events=new Map();
 const el=id=>{if(!els.has(id))els.set(id,{value:'planned',textContent:'',innerHTML:'',disabled:false,listeners:{},addEventListener(k,f){this.listeners[k]=f},replaceChildren(){this.innerHTML=''}});return els.get(id)};
 const window={addEventListener(k,f){events.set(k,f)},dispatchEvent(){}};
 vm.runInNewContext(source,{window,document:{getElementById:el},fetch,CustomEvent:class{}});return {el,events};}
const summary={planned_1_5_count:1,arrival_1_5_count:2,short_candidates:[
 {ticker:'TWI',row_key:'a',lab_verdict:'MANUAL_REVIEW',timing_details:{planned_short_1_5:true,exclusion_reasons:['PENDING_MORNING']}},
 {ticker:'FAST',row_key:'b',lab_verdict:'MANUAL_REVIEW',timing_details:{arrival_short_1_5:true}}]};
(async()=>{let calls=0;const a=env(async()=>{calls++;throw Error('Unexpected summary re-fetch')});
 a.events.get('lab-review-loaded')({detail:{run:'RUN',revision:'r1',timingSummary:summary}});
 assert.equal(calls,0);assert.match(a.el('short-horizon-status').textContent,/1 short planned holds \/ 2 fast median/);
 assert.match(a.el('short-horizon-results').innerHTML,/TWI/);assert.match(a.el('short-horizon-results').innerHTML,/PENDING_MORNING/);
 a.el('short-horizon-mode').value='arrival';a.el('short-horizon-mode').listeners.change();
 assert.match(a.el('short-horizon-results').innerHTML,/FAST/);
 let finish;const b=env(()=>new Promise(r=>{finish=r}));
 b.events.get('lab-review-loaded')({detail:{run:'OLD',revision:'old'}});
 b.el('review-run').listeners.change();
 finish({ok:true,json:async()=>({revision:'old',timing_summary:summary})});
 await new Promise(r=>setImmediate(r));
 assert.equal(b.el('short-horizon-results').innerHTML,'');
 console.log('PASS: automatic saved-summary display, timing modes, exclusions, stale response reset; zero real network');
})().catch(e=>{console.error(e);process.exitCode=1});
