/* Manual selections are research overlays, never a verdict/contract override. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else{root.LabManualBasket=api;if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',()=>api.init(document));else api.init(document);}})(globalThis,function(){
'use strict';
const identity=(run,revision,row)=>JSON.stringify([run,revision,row]);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const same=(entry,ref)=>identity(entry.run_id,entry.revision,entry.row_key)===identity(ref.run_id,ref.revision,ref.row_key);
function init(doc){
  const panel=doc.getElementById('manual-basket');if(!panel)return;
  let basket={version:0,entries:[]},busy=false,ready=false;const drafts=new Map();
  const status=message=>{doc.getElementById('basket-status').textContent=message;};
  const ref=element=>({run_id:element.dataset.run,revision:element.dataset.revision,row_key:element.dataset.rowKey});
  const current=element=>basket.entries.find(e=>same(e,ref(element)));
  function sync(){
    doc.querySelectorAll('[data-basket-select]').forEach(e=>{e.checked=Boolean(current(e));e.disabled=busy||!ready;});
    doc.querySelectorAll('[data-basket-add]').forEach(e=>{e.textContent=current(e)?'Saved in manual basket':'Save exact card';e.disabled=busy||!ready;});
    panel.querySelectorAll('button').forEach(b=>b.disabled=busy||(!ready&&b.id!=='basket-reload')||(b.dataset.basketExport&&!basket.entries.length));
  }
  function render(){
    doc.getElementById('basket-count').textContent=`${basket.entries.length} saved cards · basket version ${basket.version}`;
    doc.getElementById('basket-entries').innerHTML=basket.entries.length?'<table><thead><tr><th>Saved ticker / exact contract</th><th>Original verdict / source</th><th>Your note</th><th>Membership</th></tr></thead><tbody>'+basket.entries.map(e=>`<tr><td><strong>${esc(e.ticker)}</strong> · ${esc(e.direction||'Not recorded')}<br>${esc(e.contract_symbol||'No contract recorded — research only')}<br><small>Thesis ${esc(e.thesis_id||'not recorded')}</small></td><td>${esc(e.lab_verdict||'Not recorded')}<br><small>Run ${esc(e.run_id)}<br>Revision ${esc(e.revision)}<br>Saved ${esc(e.saved_at)}</small><details><summary>Snapshot identity</summary><small>Row ${esc(e.row_key)}<br>SHA256 ${esc(e.sha256)}</small></details></td><td><label>Research note<textarea data-basket-note="${esc(e.id)}" maxlength="4000">${esc(drafts.has(e.id)?drafts.get(e.id):e.note)}</textarea></label><button type="button" data-basket-save-note="${esc(e.id)}">Save note</button></td><td><button type="button" data-basket-remove="${esc(e.id)}">Remove from basket</button><br><small>Original snapshot and removal audit are retained.</small></td></tr>`).join('')+'</tbody></table>':'<p class="muted">No saved cards yet. Tick a review row or use “Save exact card”.</p>';
    sync();
  }
  async function json(url,options={}){
    const response=await fetch(url,{cache:'no-store',...options});const data=await response.json();
    if(!response.ok)throw new Error(data.error||data.reason||'Basket request failed');return data;
  }
  async function reload(){busy=true;sync();try{basket=await json('/api/manual-selections');ready=true;render();status('Saved on this Lab server. Refreshing the page or following a new run does not replace your selections.');}catch(e){status('Basket unavailable: '+e.message+'. No browser-only fallback was used.');}finally{busy=false;sync();}}
  async function mutate(payload){
    if(busy||!ready){status('Wait for the saved basket to finish loading.');sync();return;}
    busy=true;sync();
    try{basket=await json('/api/manual-selections',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,expected_version:basket.version})});
      if(payload.action==='note')drafts.delete(payload.id);render();status('Saved. Original evidence, contract and verdict remain unchanged.');
    }catch(e){status('Selection not confirmed: '+e.message+'. Reload the basket before retrying. Unsaved note drafts remain here.');}
    finally{busy=false;sync();}
  }
  async function download(kind){
    if(busy||!ready)return;busy=true;sync();
    try{const response=await fetch(`/api/manual-selections/export?format=${encodeURIComponent(kind)}&version=${basket.version}`,{cache:'no-store'});
      if(!response.ok){const error=await response.json();throw new Error(error.error||'Export failed');}
      const url=URL.createObjectURL(await response.blob()),a=doc.createElement('a');a.href=url;
      a.download=`lab_manual_selection_v${basket.version}_${kind}.${kind==='json'?'json':'csv'}`;
      doc.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
      status('Exported the saved basket version. JSON preserves exact types and nested evidence; CSV is spreadsheet-safe.');
    }catch(e){status('Export unavailable: '+e.message+'. Your saved selections remain intact.');}
    finally{busy=false;sync();}
  }
  doc.addEventListener('change',event=>{const e=event.target;if(!e.matches('[data-basket-select]'))return;
    const saved=current(e);if(e.checked)mutate({action:'add',...ref(e)});else if(saved)mutate({action:'remove',id:saved.id});else sync();});
  doc.addEventListener('input',event=>{const e=event.target;if(e.matches('[data-basket-note]'))drafts.set(e.dataset.basketNote,e.value);});
  doc.addEventListener('click',event=>{const b=event.target.closest('button');if(!b)return;
    if(b.matches('[data-basket-add]'))mutate({action:'add',...ref(b)});
    else if(b.dataset.basketRemove)mutate({action:'remove',id:b.dataset.basketRemove});
    else if(b.dataset.basketSaveNote){const id=b.dataset.basketSaveNote;mutate({action:'note',id,note:drafts.get(id)??basket.entries.find(e=>e.id===id).note});}
    else if(b.dataset.basketExport)download(b.dataset.basketExport);
    else if(b.id==='basket-reload')reload();
  });
  window.addEventListener('lab-review-loaded',sync);
  window.addEventListener('lab-card-loaded',sync);
  reload();
}
return {identity,same,esc,init};
});
