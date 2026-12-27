"""Цикл модели с сохраняемым состоянием и контролем лимитов."""
import json
import time
from . import config, db, guard, rules, tools
from .apply import dump, now, sandbox_preview
from .llm import LLMClient

ACTIVE = ('выполняется', 'ожидает ответа', 'ожидает подтверждения')

class ActiveRunError(Exception):
    def __init__(self, run_id, status):
        self.run_id, self.status = run_id, status
        super().__init__(f'Уже идёт запуск №{run_id} (статус {status}): дождитесь решения')

def log(conn, run_id, kind, name, args=None, result=None, ok=True, duration_ms=None):
    seq = conn.execute('SELECT COALESCE(MAX(seq),0)+1 FROM tool_log WHERE run_id=?', (run_id,)).fetchone()[0]
    conn.execute('INSERT INTO tool_log(run_id,seq,ts,kind,name,args_json,result_json,ok,duration_ms) VALUES (?,?,?,?,?,?,?,?,?)', (run_id, seq, now(), kind, name, dump(args), dump(result), int(ok), duration_ms))

def create_run(prompt, kind='manual', schedule_id=None, db_path=None):
    conn = db.connect(db_path or config.DB_PATH)
    try:
        conn.execute('BEGIN IMMEDIATE')
        active = conn.execute("SELECT id,status FROM runs WHERE status IN (?,?,?) ORDER BY id LIMIT 1", ACTIVE).fetchone()
        if active: raise ActiveRunError(active['id'], active['status'])
        limit = int(conn.execute("SELECT value FROM settings WHERE key='model_calls_limit'").fetchone()[0])
        budget = {'model_calls': 0, 'tool_calls': 0, 'tokens': 0, 'cost': 0, 'active_seconds': 0, 'model_limit': limit, 'tool_limit': config.TOOL_CALL_LIMIT, 'token_limit': config.TOKEN_LIMIT, 'time_limit': config.TIME_LIMIT_SEC}
        messages = [{'role': 'system', 'content': tools.SYSTEM_PROMPT}, {'role': 'user', 'content': prompt}]
        cur = conn.execute('INSERT INTO runs(kind,schedule_id,prompt,status,messages_json,budget_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)', (kind, schedule_id, prompt, 'выполняется', dump(messages), dump(budget), now(), now()))
        conn.commit(); return cur.lastrowid
    finally: conn.close()

def save(conn, run_id, messages, budget, status='выполняется', outcome=None, error=None, progress=None):
    conn.execute('UPDATE runs SET messages_json=?,budget_json=?,status=?,outcome=?,error=?,progress_json=?,updated_at=? WHERE id=?', (dump(messages), dump(budget), status, outcome, error, dump(progress) if progress is not None else None, now(), run_id))
    conn.commit()

def normalize_messages(messages):
    return list(messages)

def stop_limit(conn, run_id, messages, budget):
    progress = {'сделано': [f"Шагов модели: {budget['model_calls']}, вызовов инструментов: {budget['tool_calls']}"], 'осталось': ['сформировать план или дождаться подтверждения; изменения не применялись']}
    text = f"Остановлено по лимиту: шагов модели {budget['model_calls']} из {budget['model_limit']}. Сделано: {progress['сделано'][0]}. Осталось: {progress['осталось'][0]}."
    save(conn, run_id, messages, budget, 'остановлен по лимиту', outcome=text, progress=progress)
    return {'ok': False, 'status': 'остановлен по лимиту', 'message': text}

def process_run(run_id, llm=None, db_path=None):
    path = db_path or config.DB_PATH
    conn = db.connect(path)
    llm = llm or LLMClient()
    row = conn.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
    if not row:
        conn.close(); return {'ok': False, 'message': 'Запуск не найден'}
    if row['status'] != 'выполняется':
        conn.close(); return {'ok': False, 'status': row['status']}
    messages, budget = json.loads(row['messages_json']), json.loads(row['budget_json'])
    try:
        while True:
            if any(budget[a] >= budget[b] for a, b in (('model_calls','model_limit'), ('tool_calls','tool_limit'), ('tokens','token_limit'), ('active_seconds','time_limit'))):
                return stop_limit(conn, run_id, messages, budget)
            start = time.monotonic()
            response = llm.chat(normalize_messages(messages), tools.TOOL_SCHEMAS)
            elapsed = time.monotonic() - start
            budget['active_seconds'] += elapsed
            budget['model_calls'] += 1
            usage = response.get('usage') or {}
            budget['tokens'] += usage.get('total_tokens', 0) or 0
            budget['cost'] += usage.get('cost', 0) or 0
            message = response['message']
            messages.append(message)
            calls = message.get('tool_calls') or []
            log(conn, run_id, 'model', 'chat', None, message, duration_ms=round(elapsed*1000))
            save(conn, run_id, messages, budget)
            if not calls:
                raise ValueError('модель завершила ответ без плана: ' + str(message.get('content') or 'пустой ответ (возможно, кончился лимит токенов ответа)'))
            for index, call in enumerate(calls):
                if budget['tool_calls'] >= budget['tool_limit'] or budget['tokens'] >= budget['token_limit'] or budget['active_seconds'] >= budget['time_limit']:
                    for pending in calls[index:]:
                        messages.append({'role': 'tool', 'tool_call_id': pending['id'], 'content': dump({'ok': False, 'errors': ['Вызов не выполнен: достигнут лимит']})})
                    return stop_limit(conn, run_id, messages, budget)
                start = time.monotonic()
                fn = call['function']; name = fn['name']
                try:
                    args = json.loads(fn.get('arguments') or '{}')
                    if not isinstance(args, dict): raise ValueError()
                except (ValueError, TypeError):
                    args = {}; result = {'ok': False, 'errors': ['не удалось разобрать аргументы']}; status = None
                else:
                    status = None
                    if name in tools.READ_TOOLS:
                        result = tools.execute_read_tool(name, args, conn)
                    elif name == 'submit_plan':
                        payload = args.get('plan')
                        snapshot = db.snapshot_state(conn)
                        errors = guard.validate_plan(payload, snapshot)
                        if not errors:
                            report = sandbox_preview(payload, snapshot, path)
                            if not report['ok']: errors = ['Проверка на копии данных не пройдена: ' + dump(report)]
                        if errors: result = {'ok': False, 'errors': errors}
                        else:
                            version = conn.execute('SELECT COALESCE(MAX(version),0)+1 FROM plans WHERE run_id=?', (run_id,)).fetchone()[0]
                            conn.execute('INSERT INTO plans(run_id,version,status,payload_json,snapshot_json,sandbox_ok,sandbox_report_json,created_at) VALUES (?,?,?,?,?,?,?,?)', (run_id, version, 'ожидает подтверждения', dump(payload), dump(snapshot), 1, dump(report), now()))
                            result = {'ok': True}; status = 'ожидает подтверждения'
                    elif name == 'report_no_changes':
                        snapshot = db.snapshot_state(conn); placements = snapshot['placements']
                        valid = row['kind'] == 'schedule' and isinstance(args.get('message'), str) and bool(args['message'].strip()) and {p['task_id'] for p in placements} == {t['id'] for t in snapshot['tasks']} and rules.find_feasible_plan(snapshot) is not None and not rules.validate_slots(placements, snapshot) and len(rules.diff_plan(placements, placements)['kept']) == len(snapshot['tasks'])
                        result = {'ok': True} if valid else {'ok': False, 'errors': ['Сохранённый план требует проверки и перепланирования']}
                        if valid: status = 'завершён'
                    elif name == 'ask_user':
                        options = args.get('options'); question = args.get('question')
                        if not isinstance(question, str) or not question.strip() or not isinstance(options, list) or not 2 <= len(options) <= 5 or any(not isinstance(x, str) or not x.strip() for x in options):
                            result = {'ok': False, 'errors': ['Укажите вопрос и от двух до пяти вариантов ответа']}
                        else:
                            conn.execute('INSERT INTO questions(run_id,text,options_json,created_at) VALUES (?,?,?,?)', (run_id, question, dump(options), now()))
                            result = {'ok': True}; status = 'ожидает ответа'
                    else: raise ValueError('Неизвестный инструмент: ' + name)
                elapsed = time.monotonic()-start
                budget['active_seconds'] += elapsed; budget['tool_calls'] += 1
                messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': dump(result)})
                log(conn, run_id, 'tool', name, args, result, result.get('ok', True), round(elapsed*1000))
                save(conn, run_id, messages, budget, status or 'выполняется', outcome=args.get('message') if status == 'завершён' else None)
                if status:
                    for pending in calls[index + 1:]:
                        messages.append({'role': 'tool', 'tool_call_id': pending['id'], 'content': dump({'ok': False, 'errors': ['Вызов не выполнен: запуск приостановлен или завершён']})})
                    save(conn, run_id, messages, budget, status, outcome=args.get('message') if status == 'завершён' else None)
                    return {'ok': True, 'status': status}
    except Exception as exc:
        conn.rollback()
        progress = {'сделано': [f"Шагов модели: {budget['model_calls']}"], 'осталось': ['сформировать план; изменения не применялись']}
        save(conn, run_id, messages, budget, 'ошибка', error=str(exc), progress=progress)
        return {'ok': False, 'status': 'ошибка', 'message': str(exc)}
    finally: conn.close()

def answer_question(run_id, question_id, answer, llm=None, db_path=None):
    conn = db.connect(db_path or config.DB_PATH)
    try:
        with conn:
            row = conn.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
            question = conn.execute("SELECT * FROM questions WHERE id=? AND run_id=? AND status='open'", (question_id, run_id)).fetchone()
            if not row or row['status'] != 'ожидает ответа' or not question or answer not in json.loads(question['options_json']): return {'ok': False, 'message': 'Некорректный ответ'}
            messages = json.loads(row['messages_json']); messages.append({'role': 'user', 'content': answer})
            conn.execute("UPDATE questions SET status='answered',answer=?,answered_at=? WHERE id=?", (answer, now(), question_id))
            conn.execute("UPDATE runs SET status='выполняется',messages_json=?,updated_at=? WHERE id=?", (dump(messages), now(), run_id))
    finally: conn.close()
    return process_run(run_id, llm, db_path)

def continue_run(run_id, llm=None, db_path=None):
    conn = db.connect(db_path or config.DB_PATH)
    try:
        with conn:
            row = conn.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
            if not row or row['status'] != 'остановлен по лимиту': return {'ok': False, 'message': 'Запуск не остановлен по лимиту'}
            active = conn.execute('SELECT id,status FROM runs WHERE id<>? AND status IN (?,?,?)', (run_id, *ACTIVE)).fetchone()
            if active: raise ActiveRunError(active['id'], active['status'])
            budget = json.loads(row['budget_json'])
            limit = int(conn.execute("SELECT value FROM settings WHERE key='model_calls_limit'").fetchone()[0])
            budget['model_limit'] = budget['model_calls'] + limit
            conn.execute("UPDATE runs SET status='выполняется',budget_json=?,updated_at=? WHERE id=?", (dump(budget), now(), run_id))
    finally: conn.close()
    return process_run(run_id, llm, db_path)
