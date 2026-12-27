"""SQLite: схема, исходные данные и снимки."""
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from . import config
from .rules import parse_hm

SEED_PATH = config.ROOT / 'data' / 'seed.json'


def read_seed():
    return json.loads(SEED_PATH.read_text(encoding='utf-8-sig'))


def create_schema(conn):
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, title TEXT NOT NULL, date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, fixed INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, date TEXT NOT NULL, duration_min INTEGER NOT NULL CHECK(duration_min > 0), priority TEXT NOT NULL CHECK(priority IN ('Высокий','Средний','Низкий')), due_time TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS placements (id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE, date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, plan_id INTEGER, updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('manual','schedule')), schedule_id INTEGER, prompt TEXT NOT NULL, status TEXT NOT NULL, outcome TEXT, error TEXT, messages_json TEXT NOT NULL, budget_json TEXT NOT NULL, progress_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS tool_log (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL, ts TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('model','tool','event')), name TEXT NOT NULL, args_json TEXT, result_json TEXT, ok INTEGER NOT NULL DEFAULT 1, duration_ms INTEGER);
    CREATE TABLE IF NOT EXISTS plans (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), version INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL, payload_json TEXT NOT NULL, snapshot_json TEXT NOT NULL, sandbox_ok INTEGER NOT NULL DEFAULT 0, sandbox_report_json TEXT, created_at TEXT NOT NULL, decided_at TEXT);
    CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), text TEXT NOT NULL, options_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', answer TEXT, created_at TEXT NOT NULL, answered_at TEXT);
    CREATE TABLE IF NOT EXISTS schedule (id INTEGER PRIMARY KEY, run_at TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'pending', run_id INTEGER, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, error TEXT);
    CREATE TABLE IF NOT EXISTS applied_ops (plan_id INTEGER NOT NULL, task_id INTEGER NOT NULL, old_start TEXT, old_end TEXT, new_start TEXT NOT NULL, new_end TEXT NOT NULL, applied_at TEXT NOT NULL, PRIMARY KEY(plan_id, task_id));
    CREATE TABLE IF NOT EXISTS verify_results (id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES plans(id), run_id INTEGER NOT NULL, ok INTEGER NOT NULL, report_json TEXT NOT NULL, created_at TEXT NOT NULL);
    ''')


def connect(path=config.DB_PATH):
    if str(path) != ':memory:':
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    empty = not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'").fetchone()
    create_schema(conn)
    if empty:
        reset_dataset(conn)
    return conn


def reset_dataset(conn):
    seed = read_seed()
    with conn:
        for table in ('verify_results', 'applied_ops', 'questions', 'tool_log', 'plans', 'schedule', 'runs', 'placements', 'tasks', 'events', 'settings'):
            conn.execute('DELETE FROM ' + table)
        conn.execute("DELETE FROM sqlite_sequence WHERE name='tasks'")
        date = seed['plan_date']
        for e in seed['events']:
            conn.execute('INSERT INTO events VALUES (?,?,?,?,?,?)', (e['id'], e['title'], date, e['start_time'], e['end_time'], e['fixed']))
        for t in seed['tasks']:
            conn.execute('INSERT INTO tasks VALUES (?,?,?,?,?,?,?)', (t['id'], t['title'], date, t['duration_min'], t['priority'], t['due_time'], date + 'T00:00:00'))
        conn.execute("INSERT INTO settings VALUES ('model_calls_limit','10')")


def snapshot_placements(conn):
    return [dict(row) for row in conn.execute('SELECT task_id,start_time,end_time FROM placements ORDER BY task_id')]


def snapshot_state(conn):
    seed = read_seed()
    return {'date': seed['plan_date'], 'workday': seed['workday'],
            'events': [dict(r) for r in conn.execute('SELECT id,title,start_time,end_time,fixed FROM events ORDER BY id')],
            'tasks': [dict(r) for r in conn.execute('SELECT id,title,duration_min,priority,due_time FROM tasks ORDER BY id')],
            'placements': snapshot_placements(conn)}


def add_task(conn, title, duration_min, priority, due_time, plan_date):
    seed = read_seed()
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise ValueError('Название должно содержать от 1 до 200 символов')
    if type(duration_min) is not int or not 5 <= duration_min <= 480:
        raise ValueError('Длительность должна быть целым числом от 5 до 480 минут')
    if priority not in ('Высокий', 'Средний', 'Низкий'):
        raise ValueError('Неизвестный приоритет')
    try:
        due = parse_hm(due_time)
    except (ValueError, TypeError):
        raise ValueError('Срок должен быть в формате ЧЧ:ММ') from None
    if not parse_hm(seed['workday']['start']) <= due <= parse_hm(seed['workday']['end']):
        raise ValueError('Срок должен быть в пределах рабочего дня')
    if plan_date != seed['plan_date']:
        raise ValueError('Дата должна совпадать с учебным днём')
    with conn:
        cursor = conn.execute('INSERT INTO tasks (title,date,duration_min,priority,due_time,created_at) VALUES (?,?,?,?,?,?)', (title.strip(), plan_date, duration_min, priority, due_time, datetime.now().isoformat(timespec='seconds')))
    return cursor.lastrowid
