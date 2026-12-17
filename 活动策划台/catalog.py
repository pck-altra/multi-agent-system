"""Validate a venue editor submission and build a new catalog revision."""
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def calendar_day(value):
    require(isinstance(value, str), '请填写报价有效日期。')
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError('报价日期格式无效。') from None


def slot_time(value):
    require(isinstance(value, str) and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d', value), '档期时间须精确到分钟。')
    try:
        return datetime.fromisoformat(value).isoformat() + '+08:00'
    except ValueError:
        raise ValueError('档期日期或时间无效。') from None


def update(catalog, data):
    vid = data.get('venue_id')
    require(isinstance(vid,str) and re.fullmatch(r'[A-Z][A-Z0-9]{0,11}',vid), '场馆编号须为大写字母开头的 1–12 位字母数字。')
    existing = {v['venue_id'] for v in catalog['venues']}
    require(data.get('mode') == ('edit' if vid in existing else 'add'), '场馆编号已存在或编辑对象不存在。')
    name, capacity, projector = (data.get(k) for k in ('name','capacity','projector_available'))
    require(isinstance(name,str) and 0<len(name.strip())<=80,'名称须为 1–80 字。')
    require(type(capacity) is int and 1<=capacity<=1000000,'容量须为正整数，且不超过一百万。')
    require(type(projector) is bool,'请选择投影配置。')
    start, end = map(calendar_day, (data.get('valid_from'),data.get('valid_through')))
    require(start<=end,'报价截止日期须在起始日期当天或之后。')
    amounts=data.get('prices')
    require(isinstance(amounts,dict),'请填写三项价格。')
    prices=[]
    for item in ('rent','projector','materials'):
        n=amounts.get(item)
        require(type(n) in (int,float) and 0<=n<=1e8 and Decimal(str(n)).as_tuple().exponent>=-2,'各项单价须为非负金额，最多两位小数。')
        prices.append(dict(venue_id=vid,item=item,unit='per_attendee' if item=='materials' else 'per_event',
                           source_id=f'Q1-{vid}-{item}',unit_price_yuan=n))
    prior={r['source_id'] for r in catalog['slots'] if r['venue_id']==vid}
    seen=set(); slots=[]
    require(isinstance(data.get('slots'),list),'请提供档期列表。')
    for r in data['slots']:
        require(isinstance(r,dict),'档期格式错误。')
        sid=r.get('source_id')
        require(sid is None or isinstance(sid,str) and sid in prior and sid not in seen,'档期编号不属于本场馆或重复。')
        if sid:seen.add(sid)
        a,b=slot_time(r.get('start')),slot_time(r.get('end'))
        require(a[:10]==b[:10] and a<b,'档期须在同一天内，且结束晚于开始。')
        require(r.get('status') in ('available','booked'),'档期状态无效。')
        slots.append(dict(source_id=sid or 'S-'+uuid4().hex,venue_id=vid,start=a,end=b,status=r['status']))
    require(prior==seen,'缺少已有档期，请重新加载。')
    slots.sort(key=lambda r:r['start'])
    require(all(a['end']<=b['start'] for a,b in zip(slots,slots[1:])), '同一场馆的档期不能重叠。')
    def replace(rows,new):
        return [r for r in rows if r['venue_id']!=vid]+new
    venue=dict(venue_id=vid,name=name.strip(),capacity=capacity,projector_available=projector,source_id='V-'+vid)
    quote=dict(catalog['quote'],records=replace(catalog['quote']['records'],prices))
    return dict(venues=sorted(replace(catalog['venues'],[venue]),key=lambda r:r['venue_id']),
                slots=replace(catalog['slots'],slots),quote=quote,
                validity={**catalog.get('validity',{}),vid:[start,end]},rev=catalog['rev']+1)
