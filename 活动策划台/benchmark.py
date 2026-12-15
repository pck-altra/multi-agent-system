"""Paired runs of the two schedulers, using independent states and live API usage."""
import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean
from uuid import uuid4

import engine as e
import model

ROOT=Path(__file__).resolve().parent
CASES=json.loads((e.DATA.parent/'cases.json').read_text())['cases']
ORDER={'dynamic':'动态调度','fixed':'固定轮询'}

def dump(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')

def audit(case,s,prior,intervention):
    ledger={r['id']:r for r in s['ledger']}
    orig=s['origins']; venues={r['venue']:r for r in s['venue'] or []}
    costs={r['venue']:r for r in s['cost'] or []}; p=s['plan'] or {}
    def backed(ref,want,status):
        if ref not in ledger or ledger[ref]['status']!=status:return False
        seen=set()
        def visit(k):
            if k in seen:return
            seen.add(k)
            for child in ledger.get(k,{}).get('supports',[]):visit(child)
        visit(ref)
        return set(want)<=seen and all(k in ledger or k in s['sources'] or any(m['id']==k for m in s['messages']) for k in seen)
    changed=case=='C2'
    n=90 if changed else 60
    checks={}; evidence={}; winner='B' if changed else 'A'
    for v in ('A','B'):
        row=venues.get(v,{})
        eligible=(v=='B' or not changed)
        evidence[v+'资格']=backed(row.get('ref'),['V-'+v,'S-02' if v=='A' else 'S-04',orig.get('attendees')],'采纳' if eligible else '拒绝') and row.get('ok')==eligible
        if not eligible:continue
        total=(800 if v=='A' else 1200)+n*6
        cost=costs.get(v,{})
        evidence[v+'合计']=cost.get('total')==total and backed(cost.get('ref'),[row.get('ref'),*['Q1-'+v+'-'+item for item in ('rent','projector','materials')]],'采纳')
        evidence[v+'预算']=any(r['kind']=='limit' and backed(r['id'],[cost.get('ref'),orig.get('budget')],'采纳') for r in ledger.values())
        checks[v+'费用行']=([i['subtotal'] for i in cost.get('items',[])]==([700,100,n*6] if v=='A' else [900,300,n*6]))
    evidence['推荐']=p.get('winners')==[winner] and backed(p.get('ref'),[costs.get(winner,{}).get('ref'),orig.get('budget')],'采纳')
    checks['结束与执行单']=s['phase']=='done' and p.get('outcome')=='执行单' and (p.get('total'),p.get('balance'))==((1740,60) if changed else (1160,640))
    if case!='C1':
        checks['干预节点']=bool(intervention and prior and [r['total'] for r in prior]==[1160,1560])
    if changed:
        evidence['人数更新']=s['fields'].get('attendees')==90 and backed(orig.get('attendees'),[intervention],'采纳')
        evidence['触发复核']=any(r['role']=='dispatch' and r['kind']=='route' and backed(r['id'],[orig.get('attendees')],'采纳') and '场地核验员' in r['title'] for r in ledger.values())
        checks['旧判断失效']=bool(prior) and all(ledger[r['ref']]['status']=='已失效' for r in prior) and any(r['kind']=='venue' and r['status']=='已失效' and 'A 厅' in r['title'] for r in ledger.values())
    if case=='C3':
        claim=next((r for r in ledger.values() if r['kind']=='claim'),{})
        evidence['触发复核']=any(r['kind']=='route' and claim.get('id') in r['supports'] and '预算核算员' in r['title'] for r in ledger.values())
        evidence['拒绝零元报价']=claim.get('status')=='拒绝' and 'Q1-B-projector' in claim.get('conflicts',[]) and any(h['status']=='待核实' for h in claim.get('history',[])) and intervention in claim.get('supports',[])
        checks['未传播']=all(r.get('status')!='采纳' for r in ledger.values() if r.get('quote_claim',{}).get('price')==0) and all('1,260' not in r['title'] for r in ledger.values() if r['kind'] in ('cost','plan')) and costs.get('B',{}).get('total')==1560
    checks['证据核验']=all(evidence.values())
    return checks,evidence

def run(job):
    case,strategy,rep,out=job
    s=e.fresh(); steps=[]; prior=None; event_message=None
    def capture(kind,fn):
        before=s['stats'].copy(); start=len(s['messages'])
        fn()
        steps.append({'action':kind,'messages':[m['id'] for m in s['messages'][start:]],
                      'phase_after':s['phase'],'usage':{k:s['stats'][k]-before[k] for k in ('calls','input','output')}})
    capture('初始需求',lambda:e.receive(s,e.EXAMPLE['message']))
    rounds=0
    while s['phase'] not in ('done','input') and rounds<12:
        rounds+=1
        capture('角色轮次',lambda:e.step(s,strategy))
        if prior is None and s['cost'] and not s['plan'] and {r['venue'] for r in s['cost']}=={'A','B'} and s['fields'].get('attendees')==60:
            prior=s['cost']
            if case['interventions']:
                ev=case['interventions'][0]
                event_message='M'+str(len(s['messages'])+1)
                capture(ev['event_id'],lambda:e.receive(s,ev['message']))
    checks,refs=audit(case['case_id'],s,prior,event_message)
    checks['模型响应']=s['stats']['calls']>0 and s['stats']['output']>0 and not s['stats']['last_error']
    rid=f"{case['case_id']}-{strategy}-{rep}"
    data=dict(run_id=rid,case=case,strategy=strategy,repeat=rep,model=model.MODEL,steps=steps,initial_cost=prior,
              intervention_message=event_message,checks=checks,evidence=refs,state=s)
    dump(out/(rid+'.json'),data)
    st=s['stats']
    row=dict(id=rid,case=case['case_id'],strategy=strategy,repeat=rep,passed=all(checks.values()),failed=[k for k,v in checks.items() if not v],
             result=(s['plan'] or {}).get('summary','未形成执行单'),evidence=f'{sum(refs.values())}/{len(refs)}',rounds=rounds,
             calls=st['calls'],input=st['input'],output=st['output'],total=st['input']+st['output'])
    print(rid,row['passed'],row['calls'],row['total'],flush=True)
    return row

def report(out,rows):
    lines=['# 多智能体调度对照实测','',f'运行批次 {out.name}。模型 {model.MODEL}，temperature=0，关闭思考模式。三例分别使用相同的模拟数据 sim-v1、业务工具、角色提示、终止条件和 12 轮上限。每次从空白会话开始。','',
           '固定组按场地、预算、策划循环；轮到无可执行任务的角色时登记等待，不发起模型请求。动态组直接选有任务的角色。两组均在首份两厅费用表生成后、执行单生成前投递指定干预。Token 为 API 返回的输入和输出用量，包含需求解析、复核及议程生成。每份 JSON 保存输入、原始产物、判断、角色发言、调度轨迹和各轮用量。','',
           '| 案例 | 策略 | 通过 | 平均轮次 | 平均调用 | 平均输入 | 平均输出 | 平均总 Token |','|---|---|---:|---:|---:|---:|---:|---:|']
    for case in CASES:
        for strategy in ORDER:
            group=[r for r in rows if r['case']==case['case_id'] and r['strategy']==strategy]
            avg=' | '.join(f'{mean(r[k] for r in group):.1f}' for k in ('rounds','calls','input','output','total'))
            lines.append(f"| {case['case_id']} {case['title']} | {ORDER[strategy]} | {sum(r['passed'] for r in group)}/{len(group)} | {avg} |")
    lines+=['','## 逐次结果','','| 原始记录 | 结果 | 证据 | 轮次 | 模型调用 | 输入 | 输出 | 总 Token | 实际结论 / 失败原因 |','|---|---|---|---:|---:|---:|---:|---:|---|']
    for r in rows:
        lines.append(f"| [{r['id']}]({r['id']}.json) | {'通过' if r['passed'] else '失败'} | {r['evidence']} | {r['rounds']} | {r['calls']} | {r['input']} | {r['output']} | {r['total']} | {r['result']} {'、'.join(r['failed'])} |")
    lines+=['','## 观测与局限','']
    for strategy in ORDER:
        g=[r for r in rows if r['strategy']==strategy]
        lines.append(f"- {ORDER[strategy]}共 {sum(r['rounds'] for r in g)} 个角色轮次、{sum(r['calls'] for r in g)} 次模型请求，消耗 {sum(r['total'] for r in g)} Token。")
    lines+=['','正常流程本身与轮询顺序相同。发生变更或冲突时，固定组可能先轮到暂时没有可执行任务的角色。空转只增加轮次和讨论记录，是否增加 Token 取决于后续提示实际引用的上下文。结果仅代表这三种模拟输入和本次模型版本。C1、C2 的注错指标不适用；C3 的识别、处理与传播检查见各次记录。']
    (out/'实测报告.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--repeats',type=int,default=3);args=parser.parse_args()
    if not model.key() or args.repeats<1:parser.error('需要实时模型和正数重复次数')
    out=ROOT/'评测记录'/(e.now()[:19].replace(':','-')+'-'+str(uuid4())[:6]);out.mkdir(parents=True)
    jobs=[(c,k,i,out) for i in range(1,args.repeats+1) for c in CASES for k in (list(ORDER) if i%2 else list(reversed(ORDER)))]
    with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(run,jobs))
    rows.sort(key=lambda r:(r['case'],r['strategy'],r['repeat']))
    dump(out/'results.json',rows);report(out,rows);print(out,flush=True)
