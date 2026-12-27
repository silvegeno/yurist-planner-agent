"""Локальный HTTP-интерфейс планировщика."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from app import agent, apply, config, db, llm, rules, scheduler, tools


def create_server(port=None, db_path=None, llm_factory=None):
    path = db_path or config.DB_PATH
    factory = llm_factory or llm.LLMClient
    db.connect(path).close()
    lock = threading.RLock()
    stop = threading.Event()
    cache = {'model_check': None}

    def background(fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def check():
        result = llm.check_model(factory())
        cache['model_check'] = result
        return result

    def state(conn):
        snap = db.snapshot_state(conn)
        seed = db.read_seed()
        placed = {p['task_id']: p for p in snap['placements']}
        titles = {t['id']: t['title'] for t in snap['tasks']}
        result = {'model_check': cache['model_check'], 'plan_date': snap['date'], 'timezone': seed['timezone'], 'workday': snap['workday'],
                  'tasks': [{**t, 'placed': ({k: placed[t['id']][k] for k in ('start_time', 'end_time')} if t['id'] in placed else None)} for t in snap['tasks']],
                  'events': snap['events'], 'placements': [{**p, 'title': titles[p['task_id']]} for p in snap['placements']],
                  'limit': int(conn.execute("SELECT value FROM settings WHERE key='model_calls_limit'").fetchone()[0]),
                  'prompt_example': tools.PROMPT_TEXT, 'prompt_examples': tools.PROMPT_EXAMPLES,
                  'limits': {'tool_calls': config.TOOL_CALL_LIMIT, 'tokens': config.TOKEN_LIMIT, 'time_sec': config.TIME_LIMIT_SEC},
                  'run': None, 'plan': None, 'question': None, 'verify': None, 'journal': []}
        result['schedule'] = [dict(r) for r in conn.execute('SELECT s.id,s.run_at,s.status,s.run_id,r.status AS run_status,s.error FROM schedule s LEFT JOIN runs r ON r.id=s.run_id ORDER BY s.run_at,s.id')]
        run = conn.execute('SELECT * FROM runs ORDER BY id DESC LIMIT 1').fetchone()
        if run:
            result['run'] = {k: run[k] for k in ('id', 'kind', 'status', 'prompt', 'error', 'outcome')}
            result['run'].update(progress=json.loads(run['progress_json']) if run['progress_json'] else None, budget=json.loads(run['budget_json']))
            plan = conn.execute('SELECT * FROM plans WHERE run_id=? ORDER BY version DESC,id DESC LIMIT 1', (run['id'],)).fetchone()
            if plan:
                payload = json.loads(plan['payload_json'])
                result['plan'] = {k: plan[k] for k in ('id', 'version', 'status', 'sandbox_ok', 'decided_at')}
                result['plan'].update(payload=payload, sandbox_report=json.loads(plan['sandbox_report_json']) if plan['sandbox_report_json'] else None)
                if plan['status'] in ('ожидает подтверждения', 'применён'):
                    before = json.loads(plan['snapshot_json'])['placements'] if plan['status'] == 'применён' else snap['placements']
                    result['plan']['diff'] = rules.diff_plan(payload['placements'], before)
                    result['plan']['diff']['unplaced'] = payload['unplaced']
                verify = conn.execute('SELECT ok,report_json FROM verify_results WHERE plan_id=? ORDER BY id DESC LIMIT 1', (plan['id'],)).fetchone()
                if verify: result['verify'] = {'ok': bool(verify['ok']), 'report': json.loads(verify['report_json'])}
            q = conn.execute("SELECT id,text,options_json FROM questions WHERE run_id=? AND status='open' ORDER BY id DESC LIMIT 1", (run['id'],)).fetchone()
            if q: result['question'] = {'id': q['id'], 'text': q['text'], 'options': json.loads(q['options_json'])}
            result['journal'] = journal(conn, run['id'], True)
        return result

    def journal(conn, run_id, short=False):
        rows = []
        for r in conn.execute('SELECT seq,ts,kind,name,args_json,result_json,ok,duration_ms FROM tool_log WHERE run_id=? ORDER BY seq', (run_id,)):
            item = {k: r[k] for k in ('seq','ts','kind','name','ok','duration_ms')}
            item['args'] = r['args_json']
            item['result'] = (r['result_json'] or '')[:600] if short else r['result_json']
            rows.append(item)
        return rows

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_json(self, value, status=200):
            data = json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status); self.send_header('Content-Type', 'application/json; charset=utf-8'); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path in ('/', '/app.js', '/style.css'):
                name = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}[url.path]
                data = (config.ROOT / 'web' / name).read_bytes()
                mime = {'index.html': 'text/html', 'app.js': 'text/javascript', 'style.css': 'text/css'}[name]
                self.send_response(200); self.send_header('Content-Type', mime + '; charset=utf-8'); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data); return
            try:
                conn = db.connect(path)
                try:
                    if url.path == '/api/state': self.send_json(state(conn)); return
                    if url.path == '/api/journal': self.send_json({'journal': journal(conn, int(parse_qs(url.query)['run_id'][0]))}); return
                finally: conn.close()
                self.send_json({'ok': False, 'message': 'Не найдено'}, 404)
            except (ValueError, KeyError, IndexError): self.send_json({'ok': False, 'message': 'Некорректный запрос'}, 400)
            except Exception as exc: self.send_json({'ok': False, 'message': str(exc)}, 500)

        def do_POST(self):
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if size > 100000: raise ValueError('Слишком большой запрос')
                data = json.loads(self.rfile.read(size) or b'{}')
                if not isinstance(data, dict): raise ValueError('Ожидается объект JSON')
                with lock: self.handle_post(urlparse(self.path).path, data)
            except (ValueError, TypeError, json.JSONDecodeError) as exc: self.send_json({'ok': False, 'message': str(exc)}, 400)
            except agent.ActiveRunError as exc: self.send_json({'ok': False, 'message': str(exc), 'active_run': {'id': exc.run_id, 'status': exc.status}}, 409)
            except Exception as exc: self.send_json({'ok': False, 'message': str(exc)}, 500)

        def handle_post(self, url, data):
            if url == '/api/check_model': self.send_json(check()); return
            if url == '/api/run':
                prompt = data.get('prompt')
                if not isinstance(prompt, str) or not prompt.strip(): raise ValueError('Введите поручение')
                model = cache['model_check']
                if not model or not model['ok']: model = check()
                if not model['ok']: self.send_json({'ok': False, 'message': 'Модель недоступна: ' + model['detail']}, 503); return
                run_id = agent.create_run(prompt, db_path=path)
                background(agent.process_run, run_id, factory(), path)
                self.send_json({'ok': True, 'run_id': run_id}); return
            match = re.fullmatch(r'/api/plan/(\d+)/(confirm|reject)', url)
            if match:
                plan_id = int(match[1])
                result = apply.confirm_plan(plan_id, data.get('version'), path) if match[2] == 'confirm' else apply.reject_plan(plan_id, path)
                if result.get('resume_required'):
                    conn = db.connect(path)
                    try: run_id = conn.execute('SELECT run_id FROM plans WHERE id=?', (plan_id,)).fetchone()[0]
                    finally: conn.close()
                    background(apply.resume_after_stale, run_id, factory(), path)
                self.send_json(result); return
            match = re.fullmatch(r'/api/run/(\d+)/(answer|continue)', url)
            if match:
                run_id = int(match[1]); conn = db.connect(path)
                try:
                    run = conn.execute('SELECT status FROM runs WHERE id=?', (run_id,)).fetchone()
                    if match[2] == 'answer':
                        q = conn.execute("SELECT options_json FROM questions WHERE id=? AND run_id=? AND status='open'", (data.get('question_id'), run_id)).fetchone()
                        if not run or run['status'] != 'ожидает ответа' or not q or data.get('answer') not in json.loads(q[0]): raise ValueError('Некорректный ответ')
                        background(agent.answer_question, run_id, data['question_id'], data['answer'], factory(), path)
                    else:
                        if not run or run['status'] != 'остановлен по лимиту': self.send_json({'ok': False, 'message': 'Запуск не остановлен по лимиту'}, 409); return
                        active = conn.execute('SELECT id,status FROM runs WHERE status IN (?,?,?)', agent.ACTIVE).fetchone()
                        if active: raise agent.ActiveRunError(active['id'], active['status'])
                        background(agent.continue_run, run_id, factory(), path)
                finally: conn.close()
                self.send_json({'ok': True}); return
            if url == '/api/schedule':
                result = scheduler.create_schedule(data.get('run_at'), path); self.send_json(result, 200 if result['ok'] else 400); return
            conn = db.connect(path)
            try:
                if url == '/api/tasks':
                    task_id = db.add_task(conn, data.get('title'), data.get('duration_min'), data.get('priority'), data.get('due_time'), db.read_seed()['plan_date']); self.send_json({'ok': True, 'task_id': task_id}, 201); return
                if url == '/api/reset':
                    active = conn.execute('SELECT id FROM runs WHERE status IN (?,?,?) ORDER BY id LIMIT 1', agent.ACTIVE).fetchone()
                    if active: self.send_json({'ok': False, 'message': f'Идёт запуск №{active[0]}: дождитесь решения'}, 409); return
                    db.reset_dataset(conn); self.send_json({'ok': True, 'message': 'Исходные данные восстановлены'}); return
                if url == '/api/limits':
                    value = data.get('limit')
                    if type(value) is not int or not 1 <= value <= 50: raise ValueError('Лимит должен быть целым числом от 1 до 50')
                    with conn: conn.execute("UPDATE settings SET value=? WHERE key='model_calls_limit'", (str(value),))
                    self.send_json({'ok': True, 'limit': value}); return
            finally: conn.close()
            self.send_json({'ok': False, 'message': 'Не найдено'}, 404)

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        def server_close(self):
            stop.set()
            scheduler_thread.join()
            super().server_close()

    server = Server(('127.0.0.1', config.PORT if port is None else port), Handler)
    scheduler_thread = threading.Thread(target=scheduler.run_forever, kwargs={'stop_event': stop, 'db_path': path, 'poll': 1.0, 'llm_factory': factory}, daemon=True)
    scheduler_thread.start()
    background(check)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


if __name__ == '__main__':
    server, thread = create_server()
    print(f'Планировщик дня: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        thread.join()
    except KeyboardInterrupt:
        server.shutdown()
    finally:
        server.server_close()
