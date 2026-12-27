"""Однократные отложенные запуски."""
import re
import sqlite3
from datetime import datetime
from . import agent, config, db, tools
from .apply import now

def create_schedule(run_at, db_path=None):
    try:
        if not isinstance(run_at, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}', run_at): raise ValueError()
        datetime.strptime(run_at, '%Y-%m-%dT%H:%M')
    except ValueError:
        return {'ok': False, 'message': 'Укажите дату и время в формате YYYY-MM-DDTHH:MM'}
    conn = db.connect(db_path or config.DB_PATH)
    try:
        try:
            with conn: cur = conn.execute('INSERT INTO schedule(run_at,created_at) VALUES (?,?)', (run_at, now()))
            return {'ok': True, 'schedule_id': cur.lastrowid}
        except sqlite3.IntegrityError:
            return {'ok': False, 'message': 'Дубль не создан: задание на это время уже есть'}
    finally: conn.close()

def tick(now_iso=None, db_path=None, llm=None):
    path = db_path or config.DB_PATH
    conn = db.connect(path)
    try:
        due = conn.execute("SELECT id FROM schedule WHERE status='pending' AND run_at<=? ORDER BY run_at,id", ((now_iso or now())[:16],)).fetchall()
        for item in due:
            with conn:
                claimed = conn.execute("UPDATE schedule SET status='started',started_at=? WHERE id=? AND status='pending'", (now(), item['id'])).rowcount
            if not claimed: continue
            try:
                run_id = agent.create_run(tools.SCHEDULE_PROMPT_TEXT, kind='schedule', schedule_id=item['id'], db_path=path)
                with conn: conn.execute('UPDATE schedule SET run_id=? WHERE id=?', (run_id, item['id']))
                result = agent.process_run(run_id, llm=llm, db_path=path)
                done = result.get('status') in ('ожидает подтверждения', 'завершён')
                error = None if done else result.get('message', result.get('status'))
            except agent.ActiveRunError as exc:
                done, error = False, f'Пропущен: уже идёт запуск №{exc.run_id}'
            except Exception as exc:
                done, error = False, str(exc)
            with conn: conn.execute('UPDATE schedule SET status=?,error=?,finished_at=? WHERE id=?', ('done' if done else 'error', error, now(), item['id']))
    finally: conn.close()

def run_forever(stop_event, db_path=None, poll=1.0, llm_factory=None):
    while not stop_event.is_set():
        tick(db_path=db_path, llm=llm_factory() if llm_factory else None)
        stop_event.wait(poll)
