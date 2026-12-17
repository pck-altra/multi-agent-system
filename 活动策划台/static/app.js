'use strict';
const $ = id => document.getElementById(id);
const escapeHTML = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const phases = {input:'等待需求',venue:'待核验场地',budget:'待核算费用',review:'待复核报价',planner:'待生成安排',done:'本轮已结束'};
const roles = {user:['活动发起人','我'],dispatch:['调度记录','调'],venue:['场地核验员','场'],budget:['预算核算员','算'],planner:['活动策划员','策']};
const labels = {title:'主题',date:'日期',start:'开始',end:'结束',attendees:'人数',budget:'预算',projector:'投影'};
const states = ['采纳','拒绝','待核实','已失效'];
function remember(id){
  const url=new URL(location.href);
  if(id){url.searchParams.set('session',id);localStorage.setItem('campus.active',id);}
  else{url.searchParams.delete('session');localStorage.removeItem('campus.active');}
  window.history.replaceState(null,'',url);
}
let s=null, config={}, history=[], tab='chat', filter='全部', busy=false, timer=0, queued='', detailStack=[];
const yuan = v => '¥'+Number(v).toLocaleString('zh-CN',{maximumFractionDigits:2});
const refs = ids => (ids || []).map(x => '<button type="button" class="ref" data-ref="'+escapeHTML(x)+'">'+escapeHTML(x)+'</button>').join('');
const badge = v => '<span class="state" data-v="'+escapeHTML(v)+'">'+escapeHTML(v)+'</span>';
const empty = (title,msg) => '<div class="empty"><div class="seating" aria-hidden="true"></div><h3>'+escapeHTML(title)+'</h3><p>'+escapeHTML(msg)+'</p></div>';
function note(text=''){ $('notice').textContent=text; }
async function api(path,body){
  const res=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!res.ok){const d=await res.json().catch(()=>({}));const e=new Error(d.error || '请求失败（'+res.status+'）');e.status=res.status;throw e;}
  return res.json();
}
function list(){
  $('count').textContent=history.length;
  $('history').innerHTML=history.map(x=>'<button class="history '+(x.id===s?.id?'active':'')+'" data-session="'+escapeHTML(x.id)+'"><b>'+escapeHTML(x.title)+'</b><small>'+escapeHTML(x.updated.slice(5,16).replace('T',' '))+'</small></button>').join('');
}
function message(m){
  const [name,icon]=roles[m.role];
  return '<article class="msg '+(m.role==='dispatch'?'dispatch-msg':'')+'">'+(m.role==='dispatch'?'':'<span class="coin '+m.role+'">'+icon+'</span>')+'<div><h3>'+name+'<time>'+escapeHTML(m.time.slice(11,19))+'</time></h3><p>'+escapeHTML(m.text)+'</p>'+refs(m.refs)+'</div></article>';
}
function decision(e){
  return '<article class="decision"><header>'+badge(e.status)+'<b>'+roles[e.role][0]+'</b>'+refs([e.id])+'</header><p>'+escapeHTML(e.title)+'</p><div class="meta">依据 '+refs(e.supports)+'</div>'+(e.conflicts.length?'<div class="meta">冲突 '+refs(e.conflicts)+'</div>':'')+'</article>';
}
function renderPlan(){
  const p=s?.plan, cost=s?.cost || [];
  if(!p && !cost.length && !s?.venue) return empty('策划安排将在这里汇总','完成场地核验和费用核算后，可查看执行单与议程。');
  let out=p?'<h3 class="plan-title">'+escapeHTML(p.outcome)+'</h3><p class="summary">'+escapeHTML(p.summary)+refs([p.ref])+'</p>':'<p class="pending">正在形成执行单，以下为本轮已完成的产物。</p>';
  if(p?.agenda.length) out+='<h3 class="section-title">活动议程 · '+escapeHTML(s.fields.date)+'</h3>'+p.agenda.map(a=>'<div class="agenda"><time>'+escapeHTML(a.start)+'–'+escapeHTML(a.end)+'</time>'+escapeHTML(a.activity)+'</div>').join('');
  if(s?.venue) out+='<h3 class="section-title">场地核验</h3>'+s.venue.map(v=>'<div class="costrow"><span>'+escapeHTML(v.reason)+'</span>'+refs([v.ref])+'</div>').join('');
  if(cost.length) out+='<h3 class="section-title">费用明细</h3>'+cost.map(c=>'<details open><summary>'+escapeHTML(c.venue)+' 厅 · '+yuan(c.total)+'</summary>'+c.items.map(i=>'<div class="costrow"><span>'+escapeHTML(i.label)+' · '+yuan(i.unit)+' × '+i.qty+'</span><span>'+yuan(i.subtotal)+' '+refs([i.ref])+'</span></div>').join('')+refs([c.ref])+'</details>').join('');
  if(s?.notes.length) out+='<h3 class="section-title">待核实事项</h3>'+s.notes.map(id=>decision(s.ledger.find(e=>e.id===id))).join('');
  return out;
}
function render(scroll=false){
  const f=s?.fields || {};
  $('title').textContent=f.title || (s?.messages.length?'活动讨论':'新活动');
  $('phase').textContent=busy?'正在处理…':phases[s?.phase || 'input'];
  $('conditions').innerHTML=Object.entries(labels).map(([k,label])=>{
    let val=f[k];if(k==='budget' && val!=null) val=yuan(val);else if(k==='attendees' && val!=null) val+=' 人';else if(k==='projector' && val!=null) val=val?'需要':'无需';
    return '<div><dt>'+label+'</dt><dd>'+escapeHTML(val ?? '待提供')+'</dd></div>';
  }).join('');
  document.querySelectorAll('[data-tab]').forEach(el=>el.setAttribute('aria-selected',String(el.dataset.tab===tab)));
  const panel=$('panel');
  if(tab==='chat') panel.innerHTML=s?.messages.length?s.messages.map(message).join(''):empty('从一场活动开始','在下方描述你的计划，或载入模拟讲座示例。');
  if(tab==='plan') panel.innerHTML=renderPlan();
  if(tab==='ledger'){
    const entries=(s?.ledger || []).filter(e=>filter==='全部'||e.status===filter).slice().reverse();
    panel.innerHTML='<label class="filter">处理状态 <select id="filter">'+['全部',...states].map(x=>'<option '+(filter===x?'selected':'')+'>'+x+'</option>').join('')+'</select> · '+entries.length+' 条判断</label>'+ (entries.length?entries.map(decision).join(''):empty('暂无相应判断','每条判断会关联原始材料或讨论消息。'));
  }
  if(tab==='chat' && s?.phase==='done' && s?.plan)panel.insertAdjacentHTML('beforeend','<button type="button" class="outline" data-tab="plan">查看策划安排 →</button>');
  if(scroll && tab==='chat') panel.scrollTop=panel.scrollHeight;
  const active=s && !['done','input'].includes(s.phase);
  $('step').disabled=busy||!active;
  $('new').disabled=busy;
  $('send').textContent=queued?'等待提交…':s?.messages.length?'补充条件 ↗':'提交需求 ↗';
  $('send').disabled=!!queued;
  $('promptLabel').textContent=s?.messages.length?'补充或修改条件':'活动需求';
  $('flowHint').textContent=busy?'正在处理当前一轮。仍可输入补充条件。':$('auto').checked?'自动逐轮推进。输入补充条件时会暂停。':'已启用手动推进，可在任意两轮之间补充条件。';
  const st=s?.stats;
  $('runtime').textContent=(config.model || '连接中')+' · '+(config.db || '')+(st?.last_error?' · 已使用规则回退':'');
  $('runtime').title=st?'模型请求 '+st.calls+' 次；输入 '+st.input+'、输出 '+st.output+' Token。'+(st.last_error?' 最近调用错误 '+st.last_error:''):'';
  list();
}
function schedule(){
  clearTimeout(timer);
  if(!busy && s && $('auto').checked && !$('prompt').value.trim() && !['input','done'].includes(s.phase))
    timer=setTimeout(()=>act('step'),1600);
}
async function act(action,text){
  if(busy){if(action==='message'&&!queued){queued=text;render();}return;}
  clearTimeout(timer);busy=true;note();render();
  try{
    if(!s){s=await api('sessions',{});}
    const path='sessions/'+s.id;
    s=await api(path+'/'+action,{rev:s.rev,...(text?{text}:{})});
    if(action==='message') history=await api('sessions');
    remember(s.id);
  }catch(e){
    note(e.message);$('auto').checked=false;
    if(e.status===409 && s) s=await api('sessions/'+s.id);
    if(text&&!$('prompt').value) $('prompt').value=text;
  }finally{
    busy=false;render(true);
    if(queued){const next=queued;queued='';await act('message',next);}
    else schedule();
  }
}
function detail(id,back=false){
  if(!s)return;
  const j=s.ledger.find(x=>x.id===id),m=s.messages.find(x=>x.id===id),src=s.sources[id];
  if(!j&&!m&&!src)return;
  if(!back)detailStack.push(id);
  $('detailTitle').textContent=(j?'判断记录':m?'原始发言':'模拟材料')+' · '+id;
  let body='';
  if(j){
    body=badge(j.status)+'<h3>'+escapeHTML(j.title)+'</h3><p class="meta">'+roles[j.role][0]+' · '+escapeHTML(j.time)+'</p><h3 class="section-title">支持 / 来源</h3>'+refs(j.supports);
    body+='<h3 class="section-title">冲突依据</h3>'+(refs(j.conflicts)||'无');
    if(j.history?.length)body+='<h3 class="section-title">历史处理状态</h3>'+j.history.map(h=>'<div>'+badge(h.status)+' '+escapeHTML(h.time)+' '+refs([h.event])+'</div>').join('');
    if(j.superseded_by)body+='<h3 class="section-title">因本条消息失效</h3>'+refs([j.superseded_by]);
    const mentions=s.messages.filter(x=>x.refs.includes(id));
    if(mentions.length)body+='<h3 class="section-title">相关讨论</h3>'+refs(mentions.map(x=>x.id));
  }else if(m){ body='<p class="meta">'+roles[m.role][0]+' · '+escapeHTML(m.time)+'</p><p>'+escapeHTML(m.text)+'</p>'+refs(m.refs);}
  else{body='<p class="meta">来源版本 '+escapeHTML(s.catalog?.rev ? "维护版 "+s.catalog.rev : config.source_version)+'</p><pre class="source">'+escapeHTML(JSON.stringify(src,null,2))+'</pre>';}
  if(detailStack.length>1)body+='<p><button class="textbtn" id="backDetail">← 上一级</button></p>';
  $('detailBody').innerHTML=body;
  if(!$('detail').open)$('detail').showModal();
}
document.addEventListener('click',async ev=>{
  const el=ev.target.closest('button');if(!el)return;
  if(el.dataset.ref){if(!$('detail').open)detailStack=[];detail(el.dataset.ref);return;}
  if(el.id==='backDetail'){detailStack.pop();detail(detailStack.at(-1),true);return;}
  if(el.dataset.tab){tab=el.dataset.tab;render(tab==='chat');if(tab!=='chat')$('panel').scrollTop=0;return;}
  if(el.dataset.session&&!busy){clearTimeout(timer);busy=true;
    try{s=await api('sessions/'+el.dataset.session);remember(s.id);tab='chat';$('prompt').value='';note();}
    catch(e){note(e.message);}finally{busy=false;render(true);schedule();}}
});
$('close').onclick=()=>$('detail').close();
$('panel').onchange=ev=>{if(ev.target.id==='filter'){filter=ev.target.value;render();}};
$('new').onclick=()=>{clearTimeout(timer);s=null;remember(null);$('prompt').value='';tab='chat';note();render();$('prompt').focus();};
$('example').onclick=()=>{$('prompt').value=config.example || '';clearTimeout(timer);$('prompt').focus();};
$('auto').onchange=()=>{render();schedule();};$('step').onclick=()=>act('step');
$('prompt').oninput=schedule;
$('composer').onsubmit=ev=>{ev.preventDefault();const val=$('prompt').value.trim();if(!val||queued)return;$('prompt').value='';tab='chat';act('message',val);};
$('prompt').onkeydown=ev=>{if(ev.key==='Enter'&&(ev.metaKey||ev.ctrlKey)){ev.preventDefault();$('composer').requestSubmit();}};
(async()=>{try{[config,history]=await Promise.all([api('config'),api('sessions')]);const id=new URLSearchParams(location.search).get('session') || localStorage.getItem('campus.active');if(id&&history.some(x=>x.id===id))s=await api('sessions/'+id);render(true);schedule();}catch(e){note('服务连接失败。'+e.message);}})();
