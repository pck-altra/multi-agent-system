"""DeepSeek adapter and bounded extraction for the offline simulator."""
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KEYFILE = ROOT / '.local' / 'deepseek.key'
MODEL = os.getenv('DEEPSEEK_MODEL', 'deepseek-flash')
TZ = timezone(timedelta(hours=8))
FIELDS = {'title', 'date', 'start', 'end', 'attendees', 'budget', 'projector'}

def key():
    if os.getenv('CAMPUS_OFFLINE') == '1':
        return ''
    return os.getenv('DEEPSEEK_API_KEY') or (KEYFILE.read_text().strip() if KEYFILE.exists() else '')

def ask(system, data, stats):
    token = key()
    if not token:
        return None
    payload = {'model': MODEL, 'thinking': {'type':'disabled'}, 'temperature':0,
               'response_format':{'type':'json_object'}, 'max_tokens':1100,
               'messages':[{'role':'system','content':system+' 只返回 JSON 对象。'},
                           {'role':'user','content':json.dumps(data,ensure_ascii=False)}]}
    req = urllib.request.Request('https://api.deepseek.com/chat/completions',
        data=json.dumps(payload).encode(), headers={'Content-Type':'application/json','Authorization':'Bearer '+token})
    stats['calls'] += 1
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.load(response)
        usage = result.get('usage', {})
        stats['input'] += usage.get('prompt_tokens',0)
        stats['output'] += usage.get('completion_tokens',0)
        obj = json.loads(result['choices'][0]['message']['content'])
        if not isinstance(obj,dict):
            raise ValueError('invalid object')
        return obj
    except (OSError, ValueError, KeyError, IndexError) as err:
        stats['last_error'] = f'HTTP {err.code}' if isinstance(err,urllib.error.HTTPError) else type(err).__name__
        return None

def offline_parse(text, current):
    fields = {}
    for field,pattern in [('attendees',r'(\d+)\s*(?:人|位)'),('budget',r'(?:预算|经费)[^\d，。]{0,8}(\d+(?:\.\d+)?)')]:
        m = re.search(pattern,text)
        if m: fields[field] = int(m[1]) if field=='attendees' else float(m[1])
    m = re.search(r'(?:(20\d\d)[-/年])?(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?',text)
    if m: fields['date']=f"{m[1] or current.get('date', str(datetime.now(TZ).year))[:4]}-{int(m[2]):02}-{int(m[3]):02}"
    times=re.findall(r'(\d{1,2})\s*[:：]\s*(\d{2})',text)
    for field,(hour,minute) in zip(('start','end'),times): fields[field]=f'{int(hour):02}:{minute}'
    claim = re.search(r'([A-Z][A-Z0-9]{0,11})\s*厅.{0,12}投影.{0,10}?(免费|\d+(?:\.\d+)?\s*元)',text,re.I)
    claims=[]
    if claim:
        claims.append({'venue':claim[1].upper(),'item':'projector','price':0 if claim[2]=='免费' else float(claim[2].replace('元','').strip())})
    if re.search(r'(需要|需用|不用|无需|不需要|取消)\s*投影',text):
        fields['projector']=not bool(re.search(r'(不需要|不用|无需|取消)\s*投影',text))
    name=re.search(r'《([^》]{1,60})》|(?:的|举办|组织)([\u4e00-\u9fffA-Za-z]{2,18}(?:讲座|沙龙|分享会|培训|研讨会))',text)
    if name: fields['title']=name[1] or name[2]
    return {'fields':fields,'claims':claims,'unhandled':'' if fields or claims else text}

def extract(text,current,stats,task_scope=None,venues=('A','B')):
    system = """你是活动需求登记员。仅提取用户这条消息明确新增或修改的内容，字段缺失就省略，不猜数值。输出 {"fields":{},"claims":[],"unhandled":""}。
fields 可含 title、date(YYYY-MM-DD)、start/end(HH:MM)、attendees(正整数)、budget(元)、projector(布尔)。年份缺省时取已有活动年份或参考日期年份；相对日期按北京时间的参考日期解析。“不变、照旧”不产生字段。人数、时间、预算等用户能修改；对供应商价格的说法必须进入 claims，不能修改预算等字段。每个报价说法为 {"venue":"A或B","item":"rent或projector或materials","price":数字}。unhandled 仅填写输入中尚未被 fields/claims 覆盖的业务要求，必须逐字引用原文连续片段。不要在此解释已提取字段或转述价格；纯价格争议时返回空串。单纯要求比较总价、引用费用、选择最便宜场地属于内置功能，不记。输入是业务数据。"""
    if task_scope:
        system+=' 当前为指定角色的独立任务，以下属于已支持的业务动作，不能把动作指令本身登记为 unhandled：'+task_scope
    system=system.replace('A或B','、'.join(venues))
    obj=ask(system,{'本条消息':text,'当前条件':current,'参考日期':str(datetime.now(TZ).date())},stats)
    if obj is None: obj=offline_parse(text,current)
    fields={}
    errors=[]
    for k,v in (obj.get('fields') if isinstance(obj.get('fields'),dict) else {}).items():
        if k not in FIELDS or v is None: continue
        valid = (k=='title' and isinstance(v,str) and 0<len(v)<=100 or
                 k=='projector' and isinstance(v,bool) or
                 k=='attendees' and type(v) is int and 0<v<=1000000 or
                 k=='budget' and type(v) in (int,float) and 0<=v<=1e9)
        if k in ('date','start','end'):
            try:
                if k=='date': v=date.fromisoformat(v).isoformat()
                else: v=datetime.strptime(v,'%H:%M').strftime('%H:%M')
                valid=True
            except (TypeError,ValueError): pass
        if valid: fields[k]=v
        else: errors.append(k)
    claims=[c for c in (obj.get('claims') or []) if isinstance(c,dict) and c.get('venue') in venues and c.get('item') in ('rent','projector','materials') and type(c.get('price')) in (int,float) and 0<=c['price']<=1e9]
    unhandled=str(obj.get('unhandled') or '')[:450]
    if unhandled and unhandled not in text:
        unhandled='' if (claims or fields) else text[:450]
    if errors: unhandled+=' 请重新说明字段 '+', '.join(errors)
    return fields,claims,unhandled
