"""Loopback web app. Read-compute-CAS keeps slow model calls outside DB locks."""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from flask import Flask, abort, jsonify, request, render_template, send_from_directory
import engine
import model
import solo
import catalog

ROOT=Path(__file__).resolve().parent
LOCAL=ROOT/'.local'
LOCAL.mkdir(mode=0o700,exist_ok=True)
SQLITE=os.getenv('CAMPUS_SQLITE')
TABLE='campus_event_planner_sessions'
app=Flask(__name__,static_folder=str(ROOT/'static'),static_url_path='/assets')
app.config['MAX_CONTENT_LENGTH']=24000
app.json.ensure_ascii=False

@contextmanager
def db():
    if SQLITE:
        conn=sqlite3.connect(SQLITE,timeout=8)
    else:
        import psycopg2
        conn=psycopg2.connect(os.getenv('DATABASE_URL','dbname=postgres host=127.0.0.1'),connect_timeout=4)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

def execute(sql,args=(),fetch=False):
    with db() as conn:
        cur=conn.cursor()
        cur.execute(sql.replace('?', '%s') if not SQLITE else sql,args)
        return cur.fetchall() if fetch else cur.rowcount

def init_db():
    execute(f'CREATE TABLE IF NOT EXISTS {TABLE} (id VARCHAR(36) PRIMARY KEY, rev INTEGER NOT NULL, updated VARCHAR(40) NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL)')
    execute('CREATE TABLE IF NOT EXISTS campus_agent_tasks (id VARCHAR(36) PRIMARY KEY, updated VARCHAR(40) NOT NULL, role VARCHAR(12) NOT NULL, body TEXT NOT NULL)')

    execute('CREATE TABLE IF NOT EXISTS campus_venue_catalog (id INTEGER PRIMARY KEY, rev INTEGER NOT NULL, body TEXT NOT NULL)')
    execute('INSERT INTO campus_venue_catalog (id,rev,body) VALUES (1,0,?) ON CONFLICT (id) DO NOTHING',(json.dumps(engine.SEED,ensure_ascii=False),))

def current_catalog():
    return json.loads(execute('SELECT body FROM campus_venue_catalog WHERE id=1',fetch=True)[0][0])

@app.get('/venues')
def venue_page(): return app.send_static_file('venues.html')

@app.route('/api/catalog',methods=['GET','POST'])
def manage_catalog():
    current=current_catalog()
    if request.method=='GET':return jsonify(current)
    payload=request.get_json()
    if not isinstance(payload,dict):abort(400)
    if payload.get('rev')!=current['rev']:return jsonify(error='资料已更新，请重新加载后编辑。'),409
    try: updated=catalog.update(current,payload)
    except ValueError as err:return jsonify(error=str(err)),400
    count=execute('UPDATE campus_venue_catalog SET rev=?,body=? WHERE id=1 AND rev=?',
                  (updated['rev'],json.dumps(updated,ensure_ascii=False),current['rev']))
    if not count:return jsonify(error='保存时出现其他更新，请重新加载。'),409
    return jsonify(updated)

@app.get('/experiments')
def experiments():
    reports=sorted((ROOT/'评测记录').glob('*/results.json'))
    latest=reports[-1] if reports else None
    return render_template('experiments.html',batch=latest.parent.name if latest else '',
                           rows=json.loads(latest.read_text()) if latest else [])

@app.get('/experiments/<batch>/<rid>.json')
def experiment_log(batch,rid):
    import re
    if not re.fullmatch(r'[0-9T:a-f-]+',batch) or not re.fullmatch(r'C[123]-(fixed|dynamic)-[0-9]+',rid):abort(404)
    return send_from_directory(ROOT/'评测记录',batch+'/'+rid+'.json')

@app.get('/agents')
def agent_page(): return app.send_static_file('agents.html')

@app.get('/api/tasks/config')
def task_config(): return jsonify(examples=solo.EXAMPLES,rows=solo.SAMPLE_ROWS,venues=current_catalog()['venues'])

@app.post('/api/tasks')
def create_task():
    data=request.get_json()
    if not isinstance(data,dict): abort(400)
    try: result=solo.run(data.get('role'),data.get('text'),data,current_catalog())
    except solo.InputError as err: return jsonify(error=str(err)),400
    execute('INSERT INTO campus_agent_tasks (id,updated,role,body) VALUES (?,?,?,?)',
            (result['id'],result['updated'],result['role'],json.dumps(result,ensure_ascii=False)))
    return jsonify(result),201

@app.get('/api/tasks/<sid>')
def get_task(sid):
    rows=execute('SELECT body FROM campus_agent_tasks WHERE id=?',(sid,),True)
    if not rows:abort(404)
    return jsonify(json.loads(rows[0][0]))

@app.get('/api/tasks')
def list_tasks():
    rows=execute('SELECT id,role,updated FROM campus_agent_tasks ORDER BY updated DESC LIMIT 60',fetch=True)
    return jsonify([dict(id=r[0],role=r[1],updated=r[2]) for r in rows])


def read(sid):
    try: UUID(sid)
    except ValueError: abort(404)
    rows=execute(f'SELECT body FROM {TABLE} WHERE id=?',(sid,),True)
    if not rows: abort(404)
    return json.loads(rows[0][0])

@app.before_request
def same_origin():
    if request.host.split(':')[0] not in ('localhost','127.0.0.1'): abort(403)
    if request.method=='POST':
        origin=request.headers.get('Origin')
        if origin and urlsplit(origin).netloc!=request.host: abort(403)
        if not request.is_json: abort(415)

@app.after_request
def headers(resp):
    resp.headers['Cache-Control']='no-store'
    resp.headers['X-Content-Type-Options']='nosniff'
    resp.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    return resp

@app.get('/')
def home(): return app.send_static_file('index.html')

@app.get('/api/config')
def config():
    return jsonify(model=model.MODEL if model.key() else '本地规则',db='SQLite' if SQLITE else 'PostgreSQL',
                   example=engine.EXAMPLE['message'],source_version='sim-v1')

@app.get('/api/sessions')
def sessions():
    rows=execute(f'SELECT id,title,updated FROM {TABLE} ORDER BY updated DESC LIMIT 100',fetch=True)
    return jsonify([dict(id=r[0],title=r[1],updated=r[2]) for r in rows])

@app.post('/api/sessions')
def create():
    s=engine.fresh(current_catalog())
    execute(f'INSERT INTO {TABLE} (id,rev,updated,title,body) VALUES (?,?,?,?,?)',
            (s['id'],0,s['updated'],'新活动',json.dumps(s,ensure_ascii=False)))
    return jsonify(s),201

@app.get('/api/sessions/<sid>')
def get(sid): return jsonify(read(sid))

@app.post('/api/sessions/<sid>/<action>')
def change(sid,action):
    if action not in ('message','step'): abort(404)
    s=read(sid); data=request.get_json(); rev=s['rev']
    if not isinstance(data,dict): abort(400)
    if data.get('rev')!=rev: return jsonify(error='会话已更新，请读取最新讨论。'),409
    if action=='message':
        text=data.get('text')
        if not isinstance(text,str) or not 0<len(text.strip())<=2400: return jsonify(error='请输入 1 至 2400 字的活动需求。'),400
        engine.receive(s,text.strip())
    else:
        if s['phase'] in ('done','input'): return jsonify(s)
        engine.step(s)
    s['updated']=engine.now(); s['rev']+=1
    count=execute(f'UPDATE {TABLE} SET rev=?,updated=?,title=?,body=? WHERE id=? AND rev=?',
                  (s['rev'],s['updated'],s['fields'].get('title','活动讨论'),json.dumps(s,ensure_ascii=False),sid,rev))
    if not count: return jsonify(error='另一条消息已先保存，请重试。'),409
    return jsonify(s)

if __name__=='__main__':
    from wsgiref.simple_server import make_server, WSGIServer, WSGIRequestHandler
    from socketserver import ThreadingMixIn
    class Server(ThreadingMixIn, WSGIServer):
        daemon_threads=True
    class Quiet(WSGIRequestHandler):
        def log_message(self,*args): pass
    init_db()
    port=int(os.getenv('PORT', '8765'))
    print(f'校园活动策划台 http://127.0.0.1:{port}',flush=True)
    with make_server('127.0.0.1',port,app,server_class=Server,handler_class=Quiet) as server:
        server.serve_forever()
