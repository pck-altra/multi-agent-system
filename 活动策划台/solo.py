"""Run one business role with explicit user inputs and a self-contained evidence ledger."""
import math
import re

import engine as e
from model import extract

EXAMPLES={
    'venue':'请核验 2026 年 12 月 18 日 14:00 至 16:00 的场地，90 人，需要投影。',
    'budget':'请按 Q1 计算 B 厅在 2026 年 12 月 18 日办 90 人讲座的费用，需要投影，预算 1800 元。列出费用明细和余额。',
    'planner':'请依据附表为 2026 年 12 月 18 日 14:00 至 16:00 的《云计算入门》讲座排议程。60 人，需要投影，预算 1800 元。选择符合条件且总价最低的场地。'}
SAMPLE_ROWS=[{'venue':v,'status':'合格','basis':f'模拟场地核验表第 {i} 行：{cap} 座，活动时段可用，含投影。',
              'total':total,'price_basis':f'模拟费用表第 {i} 行：场租 {rent} 元、投影 {fee} 元、60 人物料 360 元。'}
             for i,(v,cap,total,rent,fee) in enumerate([('A',80,1160,700,100),('B',120,1560,900,300)],1)]

class InputError(ValueError): pass

def attachment(s,key,value):
    s['sources'][key]=value
    return key

def planner_inputs(s,rows,mid):
    if not isinstance(rows,list) or not 1<=len(rows)<=len(e.venue_ids(s)):raise InputError('请附上至少一个候选场地的核验行。')
    seen=set(); s['venue']=[]; s['cost']=[]
    for row in rows:
        if not isinstance(row,dict):raise InputError('材料行格式错误。')
        v=row.get('venue'); status=row.get('status'); basis=row.get('basis')
        if v not in e.venue_ids(s) or v in seen:raise InputError('请选择互不重复的已登记场馆。')
        seen.add(v)
        if status not in ('合格','淘汰','待核实') or not isinstance(basis,str) or not basis.strip():raise InputError(f'{v} 厅缺少核验结论或依据。')
        src=attachment(s,f'IN-V-{v}',{'来源':'用户提供的场地核验行','场地':v,'状态':status,'依据':basis})
        jid=e.evidence(s,'user','provided_venue',f'{v} 厅 · {status} · {basis}',{'合格':'采纳','淘汰':'拒绝','待核实':'待核实'}[status],[mid,src])
        s['venue'].append(dict(venue=v,ok=status=='合格',uncertain=status=='待核实',reason=basis,ref=jid))
        if status!='合格':continue
        total=row.get('total'); price_basis=row.get('price_basis')
        if type(total) not in (int,float) or not math.isfinite(total) or not 0<=total<=1e10 or not isinstance(price_basis,str) or not price_basis.strip():raise InputError(f'{v} 厅合格，请提供核定总价和费用依据。')
        src=attachment(s,f'IN-C-{v}',{'来源':'用户提供的费用核算行','场地':v,'总价':total,'依据':price_basis})
        jid=e.evidence(s,'user','provided_cost',f'{v} 厅核定 {e.money(total)} 元','采纳',[src,mid,jid])
        s['cost'].append(dict(venue=v,total=total,items=[],ref=jid))

def run(role,text,options,catalog=None):
    if not isinstance(role,str) or role not in e.ROLE:raise InputError('请选择一个已注册角色。')
    if not isinstance(text,str) or not 0<len(text.strip())<=2400:raise InputError('请输入 1 至 2400 字的任务。')
    s=e.fresh(catalog); s['role']=role; s['task']=text.strip(); s['task_options']={'venue':options.get('venue','auto')}
    mid=e.say(s,'user',s['task'])
    scope={'venue':'按条件核验指定场地或所有候选、引用台账与档期并交付核验表。',
           'budget':'按 Q1 核算指定场地的场租、投影及物料，列出明细、总价、预算余额和依据。',
           'planner':'根据用户提供的场地表和费用表比较合格候选，选择低价场地、生成议程或说明阻塞。'}
    fields,claims,note=extract(text,{},s['stats'],task_scope=scope[role],venues=e.venue_ids(s))
    required={'venue':['date','start','end','attendees','projector'],'budget':['date','attendees','projector'],'planner':e.NEED}[role]
    missing=[e.LABEL[k] for k in required if k not in fields]
    if missing:raise InputError('请在任务中补充：'+'、'.join(missing)+'。')
    if role!='budget' and fields['start']>=fields['end']:raise InputError('结束时间须晚于开始时间。')
    s['fields']=fields
    for k,v in fields.items():
        s['origins'][k]=e.evidence(s,'user','requirement',f'{e.LABEL[k]} · {v}','采纳',[mid])
    if note:
        s['notes'].append(e.evidence(s,'user','note',note,'待核实',[mid]))
    if role=='budget':
        selected=options.get('venue','auto')
        if selected not in [*e.venue_ids(s),'both','auto']:raise InputError('请选择已登记场馆。')
        mentions=set(re.findall(r'([A-Z][A-Z0-9]{0,11})\s*厅',text,re.I))
        mentions={v.upper() for v in mentions}
        targets=sorted(mentions) if selected=='auto' else e.venue_ids(s) if selected=='both' else [selected]
        if not targets and ('两厅' in text or '两个场地' in text):targets=['A','B']
        if not targets or set(targets)-set(e.venue_ids(s)):raise InputError('请指明需要核价的场地，或从核价对象中选择。')
        if mentions and not mentions.issubset(targets):raise InputError('任务中的场地与所选核价对象冲突，请统一。')
        s['venue']=[]
        for v in targets:
            src=attachment(s,'IN-'+v,{'来源':'用户指定的核价对象','场地':v})
            ref=e.evidence(s,'user','target',v+' 厅费用测算','采纳',[mid,src])
            s['venue'].append(dict(venue=v,ok=True,ref=ref))
        for c in claims:
            jid=e.evidence(s,'user','claim',f"{c['venue']} 厅{e.ITEM[c['item']]}报价 {c['price']} 元",'待核实',[mid])
            s['claims'].append({**c,'id':jid});e.review_agent(s)
        if len(targets)==1:
            start,end=e.validity(s,targets[0])
            if not start<=fields['date']<=end:
                src=attachment(s,'Q1-有效期',{'venue_id':targets[0],'from':start,'through':end})
                jid=e.evidence(s,role,'cost','缺少适用于活动日期的报价。','待核实',[mid,src])
                e.say(s,role,'请提供适用于活动日期的新报价。',[jid])
                s.update(phase='done',updated=e.now())
                return s
        e.budget_agent(s)
        if 'budget' in fields:
            for c in s['cost']:
                delta=fields['budget']-c['total'];c['balance']=delta
                c['budget_ref']=e.evidence(s,role,'limit',f"{c['venue']} 厅预算差额 {e.money(delta)} 元",'采纳' if delta>=0 else '拒绝',[c['ref'],s['origins']['budget']])
    elif role=='venue':
        targets={v.upper() for v in re.findall(r'([A-Z][A-Z0-9]{0,11})\s*厅',text,re.I)}
        e.venue_agent(s,targets=targets or None)
    else:
        planner_inputs(s,options.get('rows'),mid);e.plan_agent(s)
    s['phase']='done';s['updated']=e.now()
    return s
