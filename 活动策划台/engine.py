"""Versioned collaboration, evidence ledger and deterministic business tools."""
import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from model import TZ, ask, extract

DATA=Path(__file__).resolve().parent.parent/'模拟数据与评测'/'data'
def load(name):
    return json.loads((DATA/(name+'.json')).read_text())
VENUES=load('venues')['records']
SLOTS=load('availability')['records']
QUOTE=load('quotes')
EXAMPLE=load('requests')['records'][0]
LABEL={'title':'活动名称','date':'活动日期','start':'开始时间','end':'结束时间','projector':'投影需求','attendees':'人数','budget':'预算'}
ITEM={'rent':'场租','projector':'投影','materials':'物料'}
ROLE={'venue':'场地核验员','budget':'预算核算员','planner':'活动策划员'}
NEED=['date','start','end','attendees','budget','projector']

SEED=dict(venues=VENUES,slots=SLOTS,quote=QUOTE,validity={},rev=0)

def data_for(s): return s.get('catalog',SEED)

def validity(s,vid):
    data=data_for(s);q=data['quote']
    return data['validity'].get(vid,[q['event_date_valid_from'],q['event_date_valid_through']])

def venue_ids(s): return [v['venue_id'] for v in data_for(s)['venues']]

def now(): return datetime.now(TZ).isoformat(timespec='seconds')
def money(n): return f'{n:,.2f}'.rstrip('0').rstrip('.')
def fresh(catalog=None):
    return dict(**({'catalog':catalog} if catalog is not None else {}),id=str(uuid4()),rev=0,created=now(),updated=now(),fields={},origins={},messages=[],ledger=[],sources={},
                venue=None,cost=None,plan=None,claims=[],notes=[],phase='input',stats={'calls':0,'input':0,'output':0,'last_error':''})
def say(s,role,text,refs=()):
    entry={'id':f"M{len(s['messages'])+1}",'time':now(),'role':role,'text':text,'refs':list(refs)}
    s['messages'].append(entry)
    return entry['id']
def evidence(s,role,kind,title,status,refs,conflicts=()):
    row={'id':f"J{len(s['ledger'])+1}",'role':role,'kind':kind,'title':title,'status':status,
         'supports':list(dict.fromkeys(refs)),'conflicts':list(dict.fromkeys(conflicts)),'time':now()}
    s['ledger'].append(row)
    data=data_for(s)
    refs=set(row['supports']+row['conflicts'])
    for src in data['venues']+data['slots']+data['quote']['records']:
        if src['source_id'] in refs:s['sources'][src['source_id']]=src
    return row['id']
def record(s,id):
    return next(x for x in s['ledger'] if x['id']==id)
def retire(s,kinds,reason):
    for e in s['ledger']:
        if e['kind'] in kinds and e['status']!='已失效':
            e.update(previous=e['status'],status='已失效',superseded_by=reason)
    for kind in kinds & {'venue','cost','plan'}: s[kind]=None

def wanted(s):
    if not s['messages']: return 'input'
    if s['claims']: return 'review'
    f=s['fields']
    if any(k not in f for k in NEED) or f['end']<=f['start']: return 'input'
    if s['venue'] is None: return 'venue'
    if any(r['ok'] for r in s['venue']) and s['cost'] is None: return 'budget'
    if s['plan'] is None: return 'planner'
    return 'done'

def receive(s,text):
    mid=say(s,'user',text)
    changes,claims,note=extract(text,s['fields'],s['stats'],venues=venue_ids(s))
    changed={k for k,v in changes.items() if s['fields'].get(k)!=v}
    for k in sorted(changed):
        old=s['origins'].get(k)
        if old: record(s,old).update(status='已失效',superseded_by=mid)
        s['fields'][k]=changes[k]
        s['origins'][k]=evidence(s,'user','requirement',f"{LABEL[k]} · {changes[k]}",'采纳',[mid])
    invalid=set()
    if changed: invalid.add('plan')
    if changed & {'attendees','date','start','end','projector'}: invalid.update(('venue','cost'))
    if 'budget' in changed: invalid.add('limit')
    if 'cost' in invalid: invalid.add('limit')
    if claims or note: invalid.add('plan')
    retire(s,invalid,mid)
    if 'date' in changed:
        # A previous price check applies only to the date for which it was made.
        pending={c['id'] for c in s['claims']}
        for e in s['ledger']:
            if e['kind']=='claim' and 'quote_claim' in e and e['id'] not in pending:
                e.setdefault('history',[]).append({'status':e['status'],'time':now(),'event':mid})
                e.update(status='待核实',conflicts=[],supports=[e['supports'][0]])
                s['claims'].append({**e['quote_claim'],'id':e['id']})
                s['notes']=[jid for jid in s['notes'] if jid!=e['id']]
    for c in claims:
        claim_id=evidence(s,'user','claim',f"{c['venue']} 厅{ITEM[c['item']]}报价 {money(c['price'])} 元",'待核实',[mid])
        record(s,claim_id)['quote_claim']=c
        s['claims'].append({**c,'id':claim_id})
    if any(phrase in text for phrase in ('撤回附加要求','取消附加要求')):
        for jid in s['notes']: record(s,jid).update(status='已失效',superseded_by=mid)
        s['notes']=[]; s['plan']=None
    elif note:
        s['notes'].append(evidence(s,'user','note',note,'待核实',[mid]))
    s['phase']=wanted(s)
    updated='、'.join(LABEL[k] for k in LABEL if k in changed)
    response=('已更新'+updated+'。' if changed else '')+('报价说法已登记，先调预算员核实。' if claims else '')
    if s['phase']=='input':
        missing='、'.join(LABEL[k] for k in NEED if k not in s['fields'])
        response+=('请补充'+missing+'。') if missing else '结束时间须晚于开始时间，请修改时段。'
    if note and s['notes']: response+='附加要求已列为待核实。'
    say(s,'dispatch',response or '已收到本次补充。',[mid])

def grounded(s,role,context,options):
    """Agent chooses which verified tool findings to present; facts remain tool-owned."""
    obj=ask('你是'+ROLE[role]+'。根据本轮工具结果、用户目标和同事发言，选出最值得回应的 findings，按重要性给出其零起始下标。返回 {"selection":[0,1]}。只选已有条目。',
            {'当前目标':s['fields'],'同事发言':s['messages'][-4:],'工具产物':context,'findings':options},s['stats'])
    selected=obj.get('selection',[]) if obj else []
    valid=[v for v in selected if type(v) is int and 0<=v<len(options)] if isinstance(selected,list) else []
    return ' '.join(options[i] for i in dict.fromkeys(valid or range(len(options))))

def venue_agent(s,targets=None):
    f=s['fields']; orig=s['origins']; result=[]; lines=[]
    for v in data_for(s)['venues']:
        vid=v['venue_id']
        if targets is not None and vid not in targets:continue
        slots=[a for a in data_for(s)['slots'] if a['venue_id']==vid and a['start'][:10]==f['date']]
        covering=[a for a in slots if a['start'][11:16]<=f['start'] and a['end'][11:16]>=f['end']]
        available=any(a['status']=='available' for a in covering)
        reasons=[]
        if v['capacity']<f['attendees']: reasons.append(f"容量 {v['capacity']} 座，小于 {f['attendees']} 人")
        if f['projector'] and not v['projector_available']: reasons.append('缺少投影')
        if not available: reasons.append('时段已占用' if covering else '缺少覆盖该时段的档期记录')
        uncertain=not covering and len(reasons)==1
        msg=f"{vid} 厅"+('符合人数、设备与档期要求' if not reasons else '：'+'；'.join(reasons))
        refs=[v['source_id']]+[x['source_id'] for x in covering or slots]+[orig[k] for k in ('attendees','date','start','end','projector')]
        jid=evidence(s,'venue','venue',msg,'待核实' if uncertain else ('拒绝' if reasons else '采纳'),refs)
        result.append(dict(venue=vid, capacity=v['capacity'], projector_available=v['projector_available'],
                           slots=[a['source_id'] for a in covering], ok=not reasons,
                           uncertain=uncertain,reason=msg,ref=jid)); lines.append(msg+'。')
    s['venue']=result
    say(s,'venue',grounded(s,'venue',result,lines),[x['ref'] for x in result])

def review_agent(s):
    claim=s['claims'].pop(0); row=record(s,claim['id']); vid=claim['venue']
    quote=next((x for x in data_for(s)['quote']['records'] if x['venue_id']==vid and x['item']==claim['item']),None)
    date=s['fields'].get('date','')
    start,end=validity(s,vid)
    if not quote or not start<=date<=end:
        msg='当前活动日期缺少适用的正式报价，该说法保留为待核实。'
        if row['id'] not in s['notes']: s['notes'].append(row['id'])
    else:
        match=quote['unit_price_yuan']==claim['price']; ref=quote['source_id']; s['sources'][ref]=quote
        row.setdefault('history',[]).append({'status':row['status'],'time':now(),'event':row['supports'][0]})
        row['status']='采纳' if match else '拒绝'
        row['supports'].append(s['origins']['date'])
        row['supports' if match else 'conflicts'].append(ref)
        msg=f"{vid} 厅{ITEM[claim['item']]}的正式报价为 {money(quote['unit_price_yuan'])} 元。"+('转述与报价一致。' if match else '已拒绝冲突的转述，后续核算使用正式报价。')
    say(s,'budget',grounded(s,'budget',row,[msg]),[row['id']])

def budget_agent(s):
    f=s['fields']; result=[]; lines=[]
    for v in s['venue']:
        if not v['ok']: continue
        vid=v['venue']; items=[]; total=0; refs=[v['ref'],s['origins']['attendees'],s['origins']['projector']]
        start,end=validity(s,vid)
        if not start<=f['date']<=end:
            source='Q1-'+vid+'-validity'
            s['sources'][source]={'from':start,'through':end}
            jid=evidence(s,'budget','cost',vid+' 厅缺少适用于活动日期的报价','待核实',[source,v['ref'],s['origins']['date']])
            lines.append(record(s,jid)['title'])
            continue
        for q in data_for(s)['quote']['records']:
            if q['venue_id']!=vid or (q['item']=='projector' and not f['projector']): continue
            qty=f['attendees'] if q['unit']=='per_attendee' else 1
            subtotal=round(qty*q['unit_price_yuan'],2); total=round(total+subtotal,2); refs.append(q['source_id'])
            items.append(dict(label=ITEM[q['item']],unit=q['unit_price_yuan'],qty=qty,subtotal=subtotal,ref=q['source_id']))
        msg=f"{vid} 厅费用合计 {money(total)} 元"
        jid=evidence(s,'budget','cost',msg,'采纳',refs)
        result.append(dict(venue=vid,items=items,total=total,ref=jid))
        lines.append(msg+'。')
    s['cost']=result
    say(s,'budget',grounded(s,'budget',result,lines),[r['ref'] for r in result]+[j['id'] for j in s['ledger'] if j['kind']=='cost' and j['status']=='待核实'])

def plan_agent(s):
    f=s['fields']; candidates=[]; refs=[v['ref'] for v in s['venue']]
    for c in s['cost'] or []:
        delta=f['budget']-c['total']; vid=c['venue']
        old=next((e for e in reversed(s['ledger']) if e['kind']=='limit' and e['status']!='已失效' and c['ref'] in e['supports']),None)
        jid=old['id'] if old else evidence(s,'planner','limit',f"{vid} 厅"+(f"预算余 {money(delta)} 元" if delta>=0 else f"超支 {money(-delta)} 元"),'采纳' if delta>=0 else '拒绝',[c['ref'],s['origins']['budget']])
        refs.append(jid)
        if delta>=0: candidates.append(c)
    best=min((c['total'] for c in candidates),default=None)
    winners=[c['venue'] for c in candidates if c['total']==best]
    unpriced=[j['id'] for j in s['ledger'] if j['kind']=='cost' and j['status']=='待核实']
    refs+=unpriced
    uncertain=s['notes'] or unpriced or any(v['uncertain'] for v in s['venue'])
    result='阶段性安排' if uncertain else ('执行单' if winners else '无可行场地')
    summary=('推荐 '+'、'.join(x+' 厅' for x in winners)+f'，总价 {money(best)} 元，预算余额 {money(f["budget"]-best)} 元。' if winners else
             '需补充资料后再确定场地。' if uncertain else '所有候选均未同时满足场地和预算要求。')
    if uncertain: summary+=' 尚有待核实事项。'
    refs+=s['notes']+[e['id'] for e in s['ledger'] if e['kind']=='claim' and e['status'] in ('采纳','拒绝')]
    jid=evidence(s,'planner','plan',summary,'待核实' if uncertain else '采纳',refs)
    agenda=[]
    if winners:
        a,b=[int(f[k][:2])*60+int(f[k][3:]) for k in ('start','end')]
        n=min(3,b-a)
        prompt='你是活动策划员。根据活动名称与已核实的候选方案拟定可执行的议程。返回 {"activities":["环节内容",...]}。严格给出指定数量，每条不超过32字，贴合主题；不提供时间、场地、费用、未经证实的嘉宾或设备。'
        obj=ask(prompt,{'活动':f,'核算结果':s['cost'],'核验结果':s['venue'],'环节数':n},s['stats'])
        acts=obj.get('activities') if obj else None
        if not isinstance(acts,list) or len(acts)!=n or not all(isinstance(x,str) and 0<len(x)<=60 for x in acts):
            acts=(['签到与活动介绍',(f.get('title') or '活动')+'主题分享','交流答疑与总结'] if n==3 else ['主题分享','交流总结'][:n])
        edges=[a, a+max(1,(b-a)//8), b-max(1,(b-a)//5), b] if n==3 else list(range(a,b+1))
        stamp=lambda m:f'{m//60:02}:{m%60:02}'
        agenda=[{'start':stamp(edges[i]),'end':stamp(edges[i+1]),'activity':act} for i,act in enumerate(acts)]
    s['plan']=dict(outcome=result,summary=summary,winners=winners,total=best,balance=None if best is None else f['budget']-best,agenda=agenda,ref=jid)
    say(s,'planner',summary,[jid])

def step(s, strategy='dynamic'):
    phase=wanted(s)
    if phase not in ('review','venue','budget','planner'): return
    rationale={'review':'发现价格说法，需与正式报价交叉核实。','venue':'现行需求缺少有效的场地核验表。','budget':'可选场地已确定，需要生成有效费用表。','planner':'核验产物已齐备，可以汇总可行性及执行安排。'}[phase]
    role='budget' if phase=='review' else phase
    if strategy == 'fixed':
        order = ('venue', 'budget', 'planner')
        cursor = s.get('cursor', 0)
        scheduled = order[cursor % len(order)]
        s['cursor'] = cursor + 1
        if scheduled != role:
            reason = '本轮无可处理的有效产物，等待' + ROLE[role] + '处理。'
            refs = [s['messages'][-1]['id']]
            jid = evidence(s,'dispatch','route',ROLE[scheduled]+' · 固定轮询', '采纳',refs)
            say(s,scheduled,reason,[jid])
            return
    elif strategy != 'dynamic':
        raise ValueError('未知调度策略')
    refs=([s['claims'][0]['id']] if phase=='review' else list(s['origins'].values()) if phase=='venue' else
          [r['ref'] for r in (s['venue'] or [])]+([r['ref'] for r in (s['cost'] or [])] if phase=='planner' else []))
    did=evidence(s,'dispatch','route',ROLE[role]+' · '+rationale,'采纳',refs)
    say(s,'dispatch','交给'+ROLE[role]+'。'+rationale,[did])
    {'review':review_agent,'venue':venue_agent,'budget':budget_agent,'planner':plan_agent}[phase](s)
    s['phase']=wanted(s)
