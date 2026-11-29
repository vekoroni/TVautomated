/* One saved advisory narrative renderer shared by Lab and self-contained ETF board. */
(()=>{'use strict';
const esc=v=>String(v??'MISSING').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const keys=['what_changed','transmission','house_view','wrong_worlds','central_bank_vs_price','forced_flows','confirmation_divergence','etf_book','what_changes_our_mind'];
const text=v=>v==null?'MISSING — not supplied':typeof v==='object'?JSON.stringify(v,null,2):String(v);
const label=k=>String(k).replaceAll('_',' ').replace(/\biv\b/gi,'IV').replace(/\betf\b/gi,'ETF');
const plain=v=>v==null?'Not supplied':Array.isArray(v)?(v.length?v.map(plain).join('; '):'None supplied'):typeof v==='object'?Object.entries(v).map(([k,x])=>label(k)+': '+plain(x)).join('; '):typeof v==='boolean'?(v?'Yes':'No'):String(v);
function dollarHtml(view){
 if(!view)return '';
 const h=view.historical||{},c=view.current||{};
 return '<section data-dollar-evidence><h2>Dollar evidence · two separate clocks</h2><p><strong>'+esc(h.label)+'</strong>: '+esc(h.state)+' · observation '+esc(h.observation_date||'Missing')+' · historical reference session '+esc(h.reference_session||'Missing')+' · native publication freshness '+esc(h.freshness?.status==='WITHIN_DAILY_AGE'?'Within FRED H.10 publication age rule':label(h.freshness?.status||'MISSING'))+'. Published history, not a current DXY quote.</p><p><strong>'+esc(c.label)+'</strong>: '+esc(c.status)+' · DXY '+esc(c.dxy?.status||'MISSING')+' · FX pairs '+esc(label(c.fx_status||'MISSING'))+' · assessed at snapshot cutoff '+esc(c.assessed_at_utc)+'.</p><table><thead><tr><th>Instrument / source</th><th>Value</th><th>Source quote time (UTC)</th><th>Change vs US-close reference</th><th>Assessment</th></tr></thead><tbody>'+(c.rows||[]).map(r=>'<tr><td>'+esc(r.name||r.symbol)+' / '+esc(r.source)+'</td><td>'+esc(r.value??'Not supplied')+'</td><td>'+esc(r.last_bar_utc||'Missing')+'</td><td>'+(r.change_pct==null?'Not supplied':esc(r.change_pct)+'%')+'</td><td>'+esc(label(r.status))+'</td></tr>').join('')+'</tbody></table><p>'+esc(c.basis)+' The page is a saved snapshot; quotes do not stream.</p></section>';
}
function field(k,v){
 if(typeof v==='number'&&Number.isFinite(v)){
  if((k==='probability'||k.endsWith('_probability'))&&v>=0&&v<=1)return esc((v*100).toFixed(1))+'% <small>(authored judgement)</small>';
  if(k==='probability_change')return esc((v>=0?'+':'')+(v*100).toFixed(1))+' percentage points';
 }
 return value(v);
}
// JSON remains the record. This is presentation only: no inferred calls,
// probabilities, conversions of unknowns to zero, or changes to the binding.
function value(v){
 if(v==null)return '<span class="mc-missing">Not supplied</span>';
 if(typeof v==='boolean')return v?'Yes':'No';
 if(typeof v!=='object')return esc(v);
 if(Array.isArray(v)){
  if(!v.length)return '<span class="mc-missing">None supplied</span>';
  if(v.every(x=>x==null||typeof x!=='object'))return '<ul>'+v.map(x=>'<li>'+value(x)+'</li>').join('')+'</ul>';
  const columns=[...new Set(v.flatMap(x=>x&&typeof x==='object'&&!Array.isArray(x)?Object.keys(x):[]))];
  if(columns.length&&columns.length<=8&&v.every(x=>x&&typeof x==='object'&&!Array.isArray(x)&&Object.values(x).every(y=>y==null||typeof y!=='object')))
   return table(columns.map(label),v.map(x=>columns.map(k=>field(k,x[k]))));
  return '<div class="mc-items">'+v.map((x,i)=>'<article class="mc-item"><h4>Item '+(i+1)+'</h4>'+value(x)+'</article>').join('')+'</div>';
 }
 const entries=Object.entries(v);
 return entries.length?'<dl class="mc-fields">'+entries.map(([k,x])=>'<dt>'+esc(label(k))+'</dt><dd>'+field(k,x)+'</dd>').join('')+'</dl>':'<span class="mc-missing">No fields supplied</span>';
}
function table(head,rows){return '<div class="mc-table-wrap"><table><thead><tr>'+head.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'}
const remaining=(obj,shown)=>Object.fromEntries(Object.entries(obj||{}).filter(([k])=>!shown.includes(k)));
function observations(rows){return (rows||[]).length?table(['Source','Saved value','Observation date','Evidence clock / limitation'],rows.map(r=>[esc(r.source),value(r.value)+(r.unit?' '+esc(r.unit):''),esc(r.observation_date||'Not supplied'),value(remaining(r,['source','value','unit','observation_date']))])):'<p class="mc-missing">No source observations supplied.</p>'}
function changes(d){
 const rows=d.drivers||[];
 return table(['Driver','Previous reading','Current reading','Change'],rows.map(r=>[esc(label(r.driver)),esc(label(r.previous_state??'Not recorded')),esc(label(r.state??'Not supplied')),esc(label(r.status??'Not supplied'))]))+
  rows.map(r=>'<details class="mc-evidence"><summary>'+esc(label(r.driver))+' — source values and dates</summary>'+observations(r.source_values)+
   '<details><summary>Previous cycle observations</summary>'+observations(r.previous_source_values)+'</details>'+value(remaining(r,['driver','previous_state','state','status','source_values','previous_source_values']))+'</details>').join('')+
  '<details><summary>Short-window changes and percentiles</summary>'+value(d.short_windows)+'</details>'+value(remaining(d,['drivers','short_windows']));
}
const style='<style>.macro-cycle-view{line-height:1.5;overflow-wrap:anywhere}.macro-cycle-view .mc-section{margin:14px 0;padding:12px;border:1px solid var(--line,#cbd5e1);border-radius:8px}.macro-cycle-view summary{cursor:pointer;padding:6px 0}.macro-cycle-view .mc-fields{display:grid;grid-template-columns:minmax(9rem,1fr) minmax(0,3fr);gap:7px 16px;margin:8px 0}.macro-cycle-view dt{font-weight:600}.macro-cycle-view dd{margin:0;min-width:0}.macro-cycle-view .mc-item{border-left:2px solid var(--line,#cbd5e1);padding:4px 12px;margin:10px 0}.macro-cycle-view .mc-item h4{margin:3px 0}.macro-cycle-view .mc-table-wrap{overflow-x:auto}.macro-cycle-view table{width:100%;border-collapse:collapse}.macro-cycle-view th,.macro-cycle-view td{text-align:left;vertical-align:top;white-space:normal;padding:9px;border-bottom:1px solid var(--line,#cbd5e1)}.macro-cycle-view .mc-missing{font-style:italic}.macro-cycle-view .mc-evidence{margin:6px 0}.macro-cycle-view pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:32rem;overflow:auto}@media(max-width:650px){.macro-cycle-view .mc-fields{grid-template-columns:1fr;gap:2px}.macro-cycle-view dd{margin-bottom:9px}}</style>';
function render(host,b){
 if(!host)return;
 host.innerHTML='';
 if(!b){host.innerHTML='<h2>Macro operating cycle</h2><p>No canonical narrative attached to this archived build. Legacy descriptive evidence only; no new house view is implied.</p>';return}
 if(b.kind==='MACRO_CYCLE_FAILURE'){
  if(b.authority!=='ADVISORY_ONLY'||b.status!=='FAILED'||'narrative' in b)throw new Error('Invalid macro cycle failure block');
  host.innerHTML='<h2>Macro operating cycle</h2><p role="alert"><strong>FAILED</strong> at '+esc(b.failed_at_utc)+' — '+esc(b.error_type)+': '+esc(b.reason)+'</p>'+
   '<p>The narrative was not refreshed. The measured tables on this board are from this build; the Lab keeps the last committed publication '+esc(b.last_committed_publication_id||'NONE')+'. ADVISORY ONLY — no ticker score, veto, contract or execution authority.</p>';
  return}
 const n=b.narrative;
 const research=b.feed_chain?.research_inputs, assessment=research?.assessment||{};
 const sourceRows=Object.entries(research?.feeds||{}).map(([key,f])=>'<tr><td>'+esc(label(key))+'</td><td>'+esc(label(f.status))+'</td><td>'+esc(f.generated_at_utc||'Not bound')+'</td><td>'+esc(label(f.freshness_at_analysis||'Not assessed'))+'</td></tr>').join('');
 const v3=research?.feeds?.v3_news_narrative?.narrative;
 if(b.authority!=='ADVISORY_ONLY'||n?.authority!=='ADVISORY_ONLY'||b.narrative_id!==n.narrative_id||b.status!==n.status||JSON.stringify((n.sections||[]).map(s=>s.key))!==JSON.stringify(keys))throw Error('Macro narrative binding invalid');
 // S4 (27 Nov 2026): governed readings show the evidence behind the state, not only the label.
 const detail=(k,r)=>{const d=r.dimensions||{};
  if(k==='policy'){const a=d.administered_setting||{},f=d.fed_path_model;
   // S6.4 (28 Nov 2026): /SR3 Fed path is a MODEL for context, never part of the policy state.
   const path=!f?'':'<br>Fed path MODEL (context only, check '+esc(f.check)+'): '+(f.status!=='MODEL'?'MISSING ('+esc(f.reason)+')':
    (f.periods||[]).slice(0,6).map(p=>esc(p.contract)+' '+esc(p.reference_start)+' '+esc(p.implied_rate_pct)+'% ('+esc(p.vs_target_mid_bp)+' bp vs mid)').join('; ')+' · settled '+esc((f.periods||[])[0]?.settlement_date));
   return 'Target '+esc(a.lower_pct)+'-'+esc(a.upper_pct)+'% (changed '+esc(a.changed_on||'none in history')+'); funding '+Object.entries(d.funding_spreads_bp||{}).map(([n,v])=>esc(n)+' '+esc(v)+' bp').join(', ')+'; market rates '+esc(d.market_rate_momentum)+path}
  if(k==='inflation')return Object.entries(d.measures||{}).map(([n,m])=>esc(n)+' '+esc(m.direction)+(m.three_month_annualised_pct!=null?' ('+esc(m.three_month_annualised_pct)+'% vs '+esc(m.prior_three_month_annualised_pct)+'%)':'')).join('; ')+' · '+esc(d.evidence);
  if(k==='growth_labour')return 'Score '+esc(d.score)+' from '+esc(Object.keys(d.votes||{}).length)+' pillars'+((d.missing_pillars||[]).length?'; missing '+(d.missing_pillars||[]).map(esc).join(', '):'')+((d.stale_pillars||[]).length?'; stale '+(d.stale_pillars||[]).map(esc).join(', '):'');
  return ''};
 // S5 (27 Nov 2026): typed tripwires: own series and unit, measured value with its own date, explicit conversion.
 const trips=(n.tripwire_observations||[]).map(r=>{const c=r.tripwire||{},m=r.measurement||{},v=r.conversion;
  return '<tr><td>'+esc(r.call_id)+'<br><small>'+esc(r.origin||'WRONG_WORLD_V1')+'</small></td><td>'+esc(c.series)+' '+esc(c.operator)+' '+esc(c.level)+' '+esc(c.unit||'(unit not stated)')+'<br><small>'+esc(r.identity)+'</small></td><td>'+
   (m.value==null?'—':esc(m.value)+' '+esc(m.unit)+' · '+esc(m.observation_date))+(v?'<br><small>= '+esc(v.value_in_condition_unit)+' '+esc(v.to_unit)+' (x'+esc(v.factor)+')</small>':'')+'</td><td>'+
   esc(r.status)+(r.reason?' ('+esc(r.reason)+')':'')+(r.newly_fired?'<br><strong>NEW</strong>':'')+'</td></tr>'}).join('');
 const drivers=Object.entries(n.driver_readings||{}).map(([k,r])=>'<tr><td>'+esc(label(k))+'</td><td><span title="'+esc(r.state)+'">'+esc(label(r.state))+'</span>'+(detail(k,r)?'<br><small>'+detail(k,r)+'</small>':'')+'</td><td>'+esc(label(r.status))+'<br>'+esc(label(r.evidence_status))+'</td><td>'+esc(label(r.freshness?.status||'Freshness not supplied'))+'<br>'+esc(r.freshness?.oldest_observation_date||'Observation date not supplied')+'<br>'+(r.age_days==null?'Age not supplied':esc(r.age_days)+' days')+'</td></tr>').join('');
 let html='<h2>Macro operating cycle · canonical advisory record</h2><p><strong>'+esc(n.status)+'</strong> · ADVISORY ONLY — no ticker score, veto, contract or execution authority.</p>'+
 '<p><strong>Approval: '+esc(n.governance?.approval_state||'LEGACY — NOT ASSERTED')+'</strong> · saved synthesis driver evidence: '+esc(n.governance?.evidence_completeness||'UNASSESSED')+(Object.keys(n.governance?.evidence_gaps||{}).length?' ('+Object.entries(n.governance.evidence_gaps).map(([k,v])=>esc(k)+' '+esc(plain(v))).join(', ')+')':'')+' · option valuation: '+esc(label(assessment.option_valuation||n.governance?.valuation_readiness||'UNASSESSED'))+'</p>'+
 '<p>Reference close '+esc(n.as_of_session)+' · information cutoff '+esc(n.information_cutoff_utc)+' · '+esc(n.calc_version)+'</p>'+
 '<details><summary>Publication identity and separate clocks</summary><p>Narrative <code>'+esc(n.narrative_id)+'</code><br>SHA-256 <code>'+esc(b.narrative_sha256)+'</code></p>'+value(n.clocks)+'</details>'+
 '<section data-research-inputs><h3>Research inputs used by this analysis</h3><p><strong>'+esc(label(research?.status||'Legacy provenance only'))+'</strong>. '+esc(research?.precedence||'No v3 input provenance recorded in this archived publication.')+'</p>'+
 (sourceRows?'<table><thead><tr><th>Input</th><th>Binding</th><th>Generated</th><th>Freshness at analysis</th></tr></thead><tbody>'+sourceRows+'</tbody></table>':'')+
 '<p>Legacy USMI / news / events provenance: '+esc(b.feed_chain?.status||'UNASSESSED')+'. Legacy score gaps do not mean the v3 narrative is missing. Measured driver gaps remain separate.</p>'+
 (v3?'<details open><summary>Original v3 GPT narrative · qualitative research</summary><p>'+esc(v3.house_view||'House view not supplied')+'</p><p>Ranked scenarios, not quantified exhaustive worlds. Shared deadline: '+esc(v3.shared_deadline_utc)+'</p>'+value(v3.scenarios)+'<h4>ETF expressions / explicit stand-aside</h4>'+value(v3.etf_expressions)+'<p>Scenario probabilities: not supplied by the v3 contract. Central-bank forecast in the synthesis: '+esc(label(assessment.central_bank_call))+'.</p></details>':'')+'</section>'+
 (n.status==='STALE_AUTHORED_INPUT'?'<p role="status"><strong>Authored house view is STALE: written '+esc(n.governance?.authored_input_freshness?.age_sessions)+' US sessions before this build (limit '+esc(n.governance?.authored_input_freshness?.limit_sessions)+'). It is not current.</strong></p>':'')+
 (n.status==='INCOMPLETE_AUTHORED_INPUT'?'<p role="status"><strong>Authored house view, probabilities or ETF world marks remain incomplete. Missing is not neutral; no calls were invented.</strong></p>':'')+
 dollarHtml(b.dollar_evidence)+'<p>The driver table below preserves the original saved synthesis. Historical FRED dollar freshness and current DXY/FX are assessed separately above. Other board tables and crowd-proxy observations are supporting descriptive views, not another house narrative.</p>'+
 '<table class="mc-driver-table" style="table-layout:fixed"><colgroup><col style="width:13%"><col style="width:43%"><col style="width:20%"><col style="width:24%"></colgroup><thead><tr><th>Driver</th><th>Reading</th><th>Evidence / limits</th><th>Freshness at use</th></tr></thead><tbody>'+drivers+'</tbody></table>';
 n.sections.forEach((s,i)=>{
  let content;
  if(s.key==='house_view'){content='<p>'+esc(s.data.statement||'House view not supplied')+'</p><p>'+esc(label(assessment.house_view||(s.data.statement?'DRAFT_PRESENT':'MISSING_HOUSE_VIEW')))+'</p><p>Authored probability: '+(s.data.probability==null?'Not supplied — explicit unknown, not zero':esc((s.data.probability*100).toFixed(1))+'% — judgement, not measured')+'</p>'+(s.data.content_reason?'<p>'+esc(s.data.content_status)+': '+esc(s.data.content_reason)+'</p>':'')}
  else if(s.key==='wrong_worlds'&&v3?.scenarios?.length&&s.data?.status==='UNASSESSED'){content='<p>Qualitative alternatives are present in the v3 research above. Quantified exhaustive worlds and probabilities were not supplied; no conversion is inferred.</p>'+value(s.data)}
  else if(s.data?.status==='NOT_APPLICABLE'||s.data?.status==='UNASSESSED'){content='<p>'+esc(s.data.status)+' — '+esc(s.data.reason)+'</p>'+value(s.data)}
  else if(s.data?.status==='MISSING'){content='<p>MISSING — '+esc(s.data.reason||'Awaiting authored input')+'</p>'}
  else if(s.key==='what_changed')content=changes(s.data||{});
  else if(s.key==='confirmation_divergence')content='<h4>Authored interpretation</h4>'+value(s.data?.authored_interpretation)+'<h4>Driver evidence and disagreements</h4>'+Object.entries(s.data?.readings||{}).map(([k,r])=>'<details><summary>'+esc(label(k))+' · '+esc(label(r.state))+' · '+esc(r.status)+'</summary><p>Owner: '+esc(r.owner)+'</p>'+observations(r.source_values)+'<h4>Disagreements / superseded labels</h4>'+value(r.conflicts)+'<h4>Reading details, rules and limitations</h4>'+value(remaining(r,['state','status','owner','source_values','conflicts']))+'</details>').join('')+value(remaining(s.data,['authored_interpretation','readings']));
  else content=value(s.data);
  html+='<details class="mc-section"'+(i===0?' open':'')+'><summary><strong>'+(i+1)+'. '+esc(s.key.replaceAll('_',' '))+'</strong></summary>'+content+'</details>';
 });
 html+='<details><summary>Research governance, separate clocks, event forecasts and market scenarios</summary>'+value({clocks:n.clocks,governance:n.governance})+'</details>'+
 '<details><summary>Tripwires — advisory alerts, not event resolution or trade instructions</summary>'+(trips?'<table><thead><tr><th>Alert</th><th>Condition</th><th>Measured</th><th>Status</th></tr></thead><tbody>'+trips+'</tbody></table>':'<p>No authored tripwires or alerts.</p>')+'</details>'+
 '<details><summary>Input hashes, sources and limitations</summary>'+value({feed_chain:b.feed_chain,input_manifest:n.input_manifest,limitations:n.limitations})+'</details>'+
 '<details class="mc-technical"><summary>Technical record — raw JSON (optional)</summary><pre>'+esc(text(b))+'</pre></details>';
 host.innerHTML=style+'<div class="macro-cycle-view">'+html+'</div>';
}
globalThis.MacroCycleView={render,value,text:plain};
globalThis.DollarEvidenceView={html:dollarHtml};
})();
