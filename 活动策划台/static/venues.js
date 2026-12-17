'use strict';
const $=id=>document.getElementById(id);
let data, selected=null;
function slot(row={}) {
  const node=$('slotTemplate').content.firstElementChild.cloneNode(true);
  node.dataset.source=row.source_id||'';
  node.querySelector('.start').value=(row.start||'').slice(0,16);
  node.querySelector('.end').value=(row.end||'').slice(0,16);
  node.querySelector('select').value=row.status||'available';
  node.querySelector('button').hidden=!!row.source_id;
  node.querySelector('button').onclick=()=>node.remove();
  $('slots').append(node);
}
function openVenue(vid) {
  selected=vid;
  const v=data.venues.find(row=>row.venue_id===vid);
  $('editor').reset();$('vid').value=vid||'';$('vid').readOnly=!!v;
  $('name').value=v?.name||'';$('capacity').value=v?.capacity??'';
  $('projector').value=v && !v.projector_available?'no':'yes';
  $('heading').textContent=v?'编辑 '+v.name:'新增场馆';
  $('slots').replaceChildren();
  data.slots.filter(r=>r.venue_id===vid).forEach(slot);
  const q=data.quote,dates=data.validity[vid]||[q.event_date_valid_from,q.event_date_valid_through];
  $('from').value=dates[0];$('through').value=dates[1];
  for(const [item,id] of [['rent','rent'],['projector','projection'],['materials','materials']]){
    $(id).value=q.records.find(r=>r.venue_id===vid&&r.item===item)?.unit_price_yuan??'';
  }
  $('feedback').textContent='';$('controls').disabled=false;
}
function menu(){
  $('venues').replaceChildren(...data.venues.map(v=>{
    const b=document.createElement('button');b.className='history';b.textContent=v.venue_id+' · '+v.name+' · '+v.capacity+' 座';
    b.onclick=()=>openVenue(v.venue_id);return b;
  }));
}
async function load(){
  try{
    const res=await fetch('/api/catalog');if(!res.ok)throw Error('资料加载失败');
    data=await res.json();menu();openVenue(selected||data.venues[0]?.venue_id);$('reload').hidden=true;
  }catch(err){$('feedback').textContent=err.message;$('reload').hidden=false;}
}
$('reload').onclick=load;
$('add').onclick=()=>{if(data)openVenue(null);};
$('addSlot').onclick=()=>slot();
$('editor').onsubmit=async ev=>{
  ev.preventDefault();
  const payload={rev:data.rev,mode:selected?'edit':'add',venue_id:$('vid').value.trim(),name:$('name').value.trim(),
    capacity:Number($('capacity').value),projector_available:$('projector').value==='yes',
    valid_from:$('from').value,valid_through:$('through').value,
    prices:{rent:Number($('rent').value),projector:Number($('projection').value),materials:Number($('materials').value)},
    slots:Array.from($('slots').children,n=>({source_id:n.dataset.source||null,start:n.querySelector('.start').value,end:n.querySelector('.end').value,status:n.querySelector('select').value}))};
  $('controls').disabled=true;$('add').disabled=true;$('venues').inert=true;
  try{
    const res=await fetch('/api/catalog',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const body=await res.json();if(!res.ok){if(res.status===409)$('reload').hidden=false;throw Error(body.error||'保存失败');}
    data=body;menu();openVenue(payload.venue_id);$('feedback').textContent='已保存版本 '+data.rev+'，新活动现在可使用该资料。';
  }catch(err){$('feedback').textContent=err.message;}finally{$('controls').disabled=false;$('add').disabled=false;$('venues').inert=false;}
};
load();
