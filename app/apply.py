"""Проверка плана на копии и подтверждённая транзакционная запись."""
import json
import sqlite3
from datetime import datetime
from . import config, db, guard, rules

def now():
    return datetime.now().isoformat(timespec='seconds')

def dump(value):
    return json.dumps(value, ensure_ascii=False)

def apply_ops(conn, plan_id, payload, now_iso):
    date = db.read_seed()['plan_date']
    for p in payload['placements']:
        old = conn.execute('SELECT start_time,end_time FROM placements WHERE task_id=?', (p['task_id'],)).fetchone()
        conn.execute('INSERT INTO placements(task_id,date,start_time,end_time,plan_id,updated_at) VALUES (?,?,?,?,?,?) ON CONFLICT(task_id) DO UPDATE SET date=excluded.date,start_time=excluded.start_time,end_time=excluded.end_time,plan_id=excluded.plan_id,updated_at=excluded.updated_at', (p['task_id'], date, p['start_time'], p['end_time'], plan_id, now_iso))
        conn.execute('INSERT INTO applied_ops VALUES (?,?,?,?,?,?,?)', (plan_id, p['task_id'], old[0] if old else None, old[1] if old else None, p['start_time'], p['end_time'], now_iso))
    for item in payload['unplaced']:
        task_id = item['task_id']
        old = conn.execute('SELECT start_time,end_time FROM placements WHERE task_id=?', (task_id,)).fetchone()
        if old:
            conn.execute('DELETE FROM placements WHERE task_id=?', (task_id,))
            conn.execute('INSERT INTO applied_ops VALUES (?,?,?,?,?,?,?)', (plan_id, task_id, old[0], old[1], None, None, now_iso))

def verify_after_write(conn, plan_id, snapshot, payload):
    current = db.snapshot_state(conn)
    old = {p['task_id']: p for p in snapshot['placements']}
    actual = {p['task_id']: p for p in current['placements']}
    expected = {p['task_id']: {k: p[k] for k in ('task_id', 'start_time', 'end_time')} for p in payload['placements']}
    expected.update({p['task_id']: None for p in payload['unplaced']})
    titles = {t['id']: t['title'] for t in snapshot['tasks']}
    rows = [{'task_id': tid, 'title': titles.get(tid), 'was': old.get(tid), 'expected': p, 'actual': actual.get(tid), 'ok': actual.get(tid) == p} for tid, p in expected.items()]
    changed_other = [tid for tid in set(actual) | set(expected) if tid not in expected and actual.get(tid) is not None]
    untouched = current['tasks'] == snapshot['tasks'] and current['events'] == snapshot['events'] and current['date'] == snapshot['date'] and current['workday'] == snapshot['workday']
    ok = untouched and not changed_other and all(row['ok'] for row in rows) and not rules.validate_slots(current['placements'], current)
    return {'ok': bool(ok), 'rows': rows, 'untouched_ok': untouched, 'changed_other': changed_other}

def sandbox_preview(payload, snapshot, db_path=None):
    source = db.connect(db_path or config.DB_PATH)
    copy = sqlite3.connect(':memory:')
    copy.row_factory = sqlite3.Row
    try:
        source.backup(copy)
        apply_ops(copy, -1, payload, now())
        return verify_after_write(copy, -1, snapshot, payload)
    finally:
        copy.close()
        source.close()

def confirm_plan(plan_id, version=None, db_path=None):
    path = db_path or config.DB_PATH
    conn = db.connect(path)
    try:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM plans WHERE id=?', (plan_id,)).fetchone()
        if row is None:
            conn.rollback(); return {'ok': False, 'message': 'План не найден'}
        if row['status'] == 'применён':
            conn.rollback(); return {'ok': False, 'message': 'План уже применён'}
        snapshot = json.loads(row['snapshot_json'])
        current = db.snapshot_state(conn)
        if snapshot != current or (version is not None and version != row['version']):
            conn.execute("UPDATE plans SET status='устарел',decided_at=? WHERE id=?", (now(), plan_id))
            conn.execute("UPDATE runs SET status='ошибка',error=?,updated_at=? WHERE id=?", ('Данные изменились после подготовки плана', now(), row['run_id']))
            conn.commit(); return {'ok': False, 'status': 'устарел', 'resume_required': True}
        errors = guard.validate_apply(row, snapshot, current)
        if errors:
            conn.rollback(); return {'ok': False, 'errors': errors}
        payload = json.loads(row['payload_json'])
        previously_placed = {p['task_id'] for p in snapshot['placements']}
        operation_count = len(payload['placements']) + sum(p['task_id'] in previously_placed for p in payload['unplaced'])
        try:
            apply_ops(conn, plan_id, payload, now())
            conn.execute("UPDATE plans SET status='применён',decided_at=? WHERE id=?", (now(), plan_id))
            conn.commit()
        except Exception as exc:
            conn.rollback()
            with conn:
                conn.execute("UPDATE plans SET status='ошибка записи',decided_at=? WHERE id=?", (now(), plan_id))
                conn.execute("UPDATE runs SET status='ошибка',error=?,updated_at=? WHERE id=?", (str(exc), now(), row['run_id']))
            return {'ok': False, 'status': 'ошибка записи', 'message': str(exc)}
    finally:
        conn.close()
    conn = db.connect(path)
    try:
        report = verify_after_write(conn, plan_id, snapshot, payload)
        with conn:
            conn.execute('INSERT INTO verify_results(plan_id,run_id,ok,report_json,created_at) VALUES (?,?,?,?,?)', (plan_id, row['run_id'], int(report['ok']), dump(report), now()))
            conn.execute('UPDATE runs SET status=?,outcome=?,error=?,updated_at=? WHERE id=?', ('завершён' if report['ok'] else 'ошибка', f"Применено операций: {operation_count} из {operation_count}; события не изменены" if report['ok'] else None, None if report['ok'] else 'Проверка записи не пройдена', now(), row['run_id']))
        return {'ok': report['ok'], 'report': report}
    finally:
        conn.close()

def reject_plan(plan_id, db_path=None):
    conn = db.connect(db_path or config.DB_PATH)
    try:
        with conn:
            row = conn.execute('SELECT * FROM plans WHERE id=?', (plan_id,)).fetchone()
            if not row or row['status'] != 'ожидает подтверждения': return {'ok': False, 'message': 'План не ожидает подтверждения'}
            conn.execute("UPDATE plans SET status='отклонён',decided_at=? WHERE id=?", (now(), plan_id))
            message = 'План отклонён. Календарь не изменён.'
            conn.execute("UPDATE runs SET status='отклонён',outcome=?,updated_at=? WHERE id=?", (message, now(), row['run_id']))
        return {'ok': True, 'message': message}
    finally: conn.close()

def resume_after_stale(run_id, llm=None, db_path=None):
    from . import agent
    conn = db.connect(db_path or config.DB_PATH)
    try:
        with conn:
            row = conn.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
            if not row or not conn.execute("SELECT 1 FROM plans WHERE run_id=? AND status='устарел'", (run_id,)).fetchone(): return {'ok': False}
            messages = json.loads(row['messages_json'])
            messages.append({'role': 'user', 'content': 'Данные изменились после подготовки плана: сформируй обновлённый план заново.'})
            conn.execute("UPDATE runs SET status='выполняется',error=NULL,messages_json=?,updated_at=? WHERE id=?", (dump(messages), now(), run_id))
    finally: conn.close()
    return agent.process_run(run_id, llm=llm, db_path=db_path)
