'use strict';
const $=id=>document.getElementById(id);
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const names={venue:'场地核验员',budget:'预算核算员',planner:'活动策划员'};
const hints={venue:'提供日期、起止时段、人数和投影需求。',budget:'提供场地、活动日期、人数和投影需求；填写预算可同时检查余额。',planner:'提供预算、日期、起止时段、人数和投影需求，再附上候选材料。'};
const defaults={venue:'',budget:'',planner:''};
let role='venue', active=null, busy=false, config;
async function api(path,body){
  const r=await fetch('/api/tasks'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json().catch(()=>({})); if(!r.ok)throw Error(d.error || '无法读取任务（'+r.status+'）');return d;
}
function displayRole(k){
  role=k;$('hint').textContent=hints[k];$('taskText').value=defaults[k];
  $('budgetOptions').hidden=k!=='budget';$('materials').hidden=k!=='planner';
  document.querySelectorAll('[data-role]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.role===k)));
}
function selectRole(k){
  defaults[role]=$('taskText').value;displayRole(k);active=null;
  $('result').replaceChildren();$('feedback').textContent='';window.history.replaceState(null,'','/agents?role='+k);
}
function renderRows(rows=[]){
  $('rows').innerHTML=config.venues.map(entry=>entry.venue_id).map(v=>{
    const r=rows.find(x=>x.venue===v)||{};
    return '<fieldset class="matrow" data-v="'+v+'"><legend><label><input type="checkbox" class="include" '+(r.venue?'checked':'')+'> 使用 '+v+' 厅材料</label></legend><label>核验结论<select class="statusField">'+['合格','淘汰','待核实'].map(st=>'<option '+(r.status===st?'selected':'')+'>'+st+'</option>').join('')+'</select></label><label>容量、档期与设备依据<input class="basis" maxlength="400" value="'+esc(r.basis)+'"></label><label>核定总价（元）<input class="total" type="number" min="0" step=".01" value="'+esc(r.total)+'"></label><label>费用表行号或计算明细<input class="priceBasis" maxlength="400" value="'+esc(r.price_basis)+'"></label></fieldset>';
  }).join('');
  for(const row of $('rows').children) enableRow(row);
}
function enableRow(row){
  const on=row.querySelector('.include').checked, priced=on&&row.querySelector('select').value==='合格';
  row.querySelector('select').disabled=!on;row.querySelector('.basis').disabled=!on;
  row.querySelector('.total').disabled=!priced;row.querySelector('.priceBasis').disabled=!priced;
}
function readRows(){
  return [...$('rows').children].filter(el=>el.querySelector('.include').checked).map(el=>{
    const val=el.querySelector('.total').value;
    return {venue:el.dataset.v,status:el.querySelector('select').value,basis:el.querySelector('.basis').value,
      total:val===''?null:Number(val),price_basis:el.querySelector('.priceBasis').value};
  });
}
async function archive(){
  const items=await api('');$('archive').innerHTML=items.map(x=>'<button class="history" data-id="'+esc(x.id)+'"><b>'+names[x.role]+'</b><small>'+esc(x.updated.slice(5,19).replace('T',' '))+' · '+esc(x.id.slice(0,6))+'</small></button>').join('')||'<p class="hint">运行后的产物可在这里重看。</p>';
}
const yuan=n=>'¥'+Number(n).toLocaleString('zh-CN');
const link=id=>'<button class="ref" type="button" data-ref="'+esc(id)+'">'+esc(id)+'</button>';
function show(s){
  active=s;displayRole(s.role);$('taskText').value=s.task;defaults[s.role]=s.task;
  if(s.role==='planner')renderRows(s.venue.map(v=>{const vr=s.sources['IN-V-'+v.venue],c=s.sources['IN-C-'+v.venue];return {venue:v.venue,status:vr['状态'],basis:vr['依据'],total:c?.['总价'],price_basis:c?.['依据']};}));
  if(s.role==='budget')$('target').value=s.task_options?.venue || 'auto';
  let out='<h2>'+({venue:'场地核验表',budget:'费用明细',planner:'策划执行单'}[s.role])+'</h2>';
  if(s.role==='venue')for(const v of s.venue)out+='<div class="decision"><b>'+esc(v.reason)+'</b><p>'+v.capacity+' 座 · '+(v.projector_available?'配有投影':'无投影')+' · 覆盖时段 '+(v.slots.map(link).join('')||'待核实')+'</p>'+link(v.ref)+'</div>';
  if(s.role==='budget'){
    if(!s.cost?.length)out+='<p>当前费用待核实。</p>';
    for(const c of s.cost||[])out+='<h3 class="section-title">'+c.venue+' 厅 · '+yuan(c.total)+'</h3>'+c.items.map(i=>'<div class="costrow"><span>'+esc(i.label)+' · '+yuan(i.unit)+' × '+i.qty+'</span><span>'+yuan(i.subtotal)+' '+link(i.ref)+'</span></div>').join('')+'<p>'+link(c.ref)+(c.balance!=null?' 预算余额 '+yuan(c.balance)+' '+link(c.budget_ref):'')+'</p>';
  }
  if(s.plan)out+='<p>'+esc(s.plan.summary)+' '+link(s.plan.ref)+'</p>'+s.plan.agenda.map(a=>'<div class="agenda"><time>'+a.start+'–'+a.end+'</time>'+esc(a.activity)+'</div>').join('');
  out+='<h3 class="section-title">判断与依据</h3>'+s.ledger.map(j=>'<details id="ev-'+esc(j.id)+'"><summary><span class="state" data-v="'+esc(j.status)+'">'+esc(j.status)+'</span> '+esc(j.title)+'</summary><p>支持或来源 '+j.supports.map(link).join(' ')+'</p>'+(j.conflicts.length?'<p>冲突 '+j.conflicts.map(link).join(' ')+'</p>':'')+'</details>').join('');
  out+='<h3 class="section-title">原始记录</h3>'+[...s.messages.map(m=>[m.id,m.text]),...Object.entries(s.sources).map(([k,v])=>[k,JSON.stringify(v,null,2)])].map(([k,v])=>'<details id="ev-'+esc(k)+'"><summary>'+esc(k)+'</summary><pre class="source">'+esc(v)+'</pre></details>').join('');
  $('result').innerHTML=out;$('feedback').textContent=names[s.role]+'已完成 · 模型请求 '+s.stats.calls+' 次 · 输入 '+s.stats.input+' / 输出 '+s.stats.output+' Token'+(s.stats.last_error?' · 模型异常，已回退':'');
  window.history.replaceState(null,'','/agents?task='+s.id);
}
function lock(on){busy=on;document.querySelectorAll('#taskForm button,[data-role],#archive button').forEach(b=>b.disabled=on);}
document.addEventListener('click',async ev=>{
  const el=ev.target.closest('button');if(!el)return;
  if(el.dataset.ref){const target=$('ev-'+el.dataset.ref);if(target){target.open=true;target.scrollIntoView({block:'center'});}return;}
  if(busy)return;
  if(el.dataset.role)selectRole(el.dataset.role);
  if(el.dataset.id){lock(true);try{show(await api('/'+el.dataset.id));}catch(e){$('feedback').textContent=e.message;}finally{lock(false);}}
});
$('rows').onchange=e=>enableRow(e.target.closest('fieldset'));
$('sample').onclick=()=>{$('taskText').value=config.examples[role];if(role==='planner')renderRows(config.rows);if(role==='budget')$('target').value='auto';};
$('taskForm').onsubmit=async ev=>{
  ev.preventDefault();if(busy)return;lock(true);$('feedback').textContent='正在运行'+names[role]+'…';$('result').replaceChildren();
  try{show(await api('',{role,text:$('taskText').value,venue:$('target').value,rows:readRows()}));await archive();}
  catch(e){$('feedback').textContent=e.message;}finally{lock(false);}
};
(async()=>{try{config=await api('/config');$('target').replaceChildren(new Option('按任务中的场地','auto'),...config.venues.map(v=>new Option(v.name,v.venue_id)),new Option('全部场馆','both'));renderRows();const params=new URLSearchParams(location.search);displayRole(Object.hasOwn(names,params.get('role'))?params.get('role'):'venue');await archive();if(params.has('task'))show(await api('/'+encodeURIComponent(params.get('task'))));}catch(e){$('feedback').textContent=e.message;}})();
