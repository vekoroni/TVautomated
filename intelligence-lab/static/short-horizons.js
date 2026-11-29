/* Explicit, saved-manifest-only short-horizon discovery. No provider/full-book load. */
(()=>{'use strict';
let current=null, loaded=null, sequence=0;
const byId=id=>document.getElementById(id),esc=v=>String(v??'Not recorded').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function render(){
if(!loaded)return;
const mode=byId('short-horizon-mode').value,rows=(loaded.short_candidates||[]).filter(r=>r.timing_details[mode==='planned'?'planned_short_1_5':'arrival_short_1_5']);
byId('short-horizon-status').textContent=`${rows.length} saved candidates · ${loaded.planned_1_5_count} short planned holds / ${loaded.arrival_1_5_count} fast median arrivals in this run. Published verdicts and exclusions remain in force; this is not an entry-ready list.`;
byId('short-horizon-results').innerHTML='<table><thead><tr><th>Ticker</th><th>Arrival / planned / remaining</th><th>Published review</th><th>Exclusions / counterevidence</th></tr></thead><tbody>'+rows.map(r=>{const t=r.timing_details;return `<tr><td><button data-short-row="${esc(r.row_key)}" type="button">${esc(r.ticker)}</button></td><td>${esc(t.arrival_median_sessions)} / ${esc(t.planned_hold_sessions)} / ${esc(t.remaining_hold_sessions)} sessions</td><td>${esc(r.lab_verdict)}<br>${esc(t.expiry_session_check_state)}</td><td>${esc((t.exclusion_reasons||[]).join(' · ')||'No additional saved exclusion reason recorded; inspect the card and quote freshness. Entry is not authorised.')}</td></tr>`}).join('')+'</tbody></table>';
}
function reset(){++sequence;current=null;loaded=null;byId('short-horizon-results').replaceChildren();byId('short-horizon-status').textContent='Waiting for a coherent saved run…';byId('short-horizon-load').disabled=true;}
window.addEventListener('lab-review-reset',reset);
byId('review-run').addEventListener('change',reset);
byId('review-refresh').addEventListener('click',reset);
function acceptReview(e){if(current?.run!==e.detail.run||current?.revision!==e.detail.revision){reset();current=e.detail;byId('short-horizon-load').disabled=false;if(e.detail.timingSummary){loaded=e.detail.timingSummary;render()}else return load()}}
window.addEventListener('lab-review-loaded',acceptReview);
byId('short-horizon-mode').addEventListener('change',render);
async function load(){if(!current){byId('short-horizon-status').textContent='Waiting for a coherent saved run…';return}const pin={...current},ticket=++sequence;byId('short-horizon-load').disabled=true;try{const response=await fetch(`/api/lab/${encodeURIComponent(pin.run)}/summary`,{cache:'no-store'});if(!response.ok)throw Error('Saved summary unavailable');const data=await response.json();if(ticket!==sequence||!current||current.run!==pin.run||current.revision!==pin.revision)return;if(data.revision!==pin.revision)throw Error('Revision changed; use Refresh');if(!data.timing_summary)throw Error('Timing publication not available for this historical run');loaded=data.timing_summary;render()}catch(e){if(ticket===sequence)byId('short-horizon-status').textContent=e.message}finally{if(ticket===sequence)byId('short-horizon-load').disabled=false}}
byId('short-horizon-load').addEventListener('click',load);
byId('short-horizon-results').addEventListener('click',e=>{const button=e.target.closest('[data-short-row]');if(button&&current)window.dispatchEvent(new CustomEvent('lab-convexity-select',{detail:{...current,rowKey:button.dataset.shortRow}}))});
if(window.LabPublishedReview)acceptReview({detail:window.LabPublishedReview});
})();
