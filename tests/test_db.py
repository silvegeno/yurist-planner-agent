import unittest
from app import db


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(':memory:')
        self.addCleanup(self.conn.close)

    def test_seed(self):
        s = db.snapshot_state(self.conn)
        self.assertEqual((len(s['events']), len(s['tasks']), len(s['placements'])), (3, 4, 0))

    def test_add_valid(self):
        self.assertEqual(db.add_task(self.conn, 'Новая', 60, 'Высокий', '13:00', '2027-01-18'), 5)
        self.assertEqual(db.snapshot_state(self.conn)['tasks'][-1]['title'], 'Новая')

    def test_add_invalid(self):
        cases = [('', 60, 'Высокий', '13:00'), ('x', 0, 'Высокий', '13:00'), ('x', 60, 'Обычный', '13:00'), ('x', 60, 'Высокий', '19:00'), ('x', 60, 'Высокий', '9:00'), ('x', True, 'Высокий', '13:00'), ('x'*201, 60, 'Высокий', '13:00')]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                db.add_task(self.conn, *args, '2027-01-18')

    def test_invalid_date(self):
        with self.assertRaises(ValueError):
            db.add_task(self.conn, 'x', 60, 'Высокий', '13:00', '2027-01-19')

    def test_reset_clears_harness(self):
        original = db.snapshot_state(self.conn)
        self.conn.execute("INSERT INTO runs (kind,prompt,status,messages_json,budget_json,created_at,updated_at) VALUES ('manual','x','x','[]','{}','x','x')")
        self.conn.execute("INSERT INTO plans (run_id,status,payload_json,snapshot_json,created_at) VALUES (1,'x','{}','{}','x')")
        self.conn.execute("INSERT INTO verify_results (plan_id,run_id,ok,report_json,created_at) VALUES (1,1,1,'{}','x')")
        self.conn.execute("INSERT INTO tool_log (run_id,seq,ts,kind,name) VALUES (1,1,'x','event','x')")
        self.conn.execute("INSERT INTO questions (run_id,text,options_json,created_at) VALUES (1,'x','[]','x')")
        self.conn.execute("INSERT INTO schedule (run_at,created_at) VALUES ('x','x')")
        self.conn.execute("INSERT INTO applied_ops VALUES (1,1,NULL,NULL,'09:00','10:00','x')")
        self.conn.execute("INSERT INTO placements (task_id,date,start_time,end_time,updated_at) VALUES (1,'x','x','x','x')")
        self.conn.execute("UPDATE settings SET value='2'")
        db.reset_dataset(self.conn)
        for name in ('runs','plans','verify_results','tool_log','questions','schedule','applied_ops','placements'):
            self.assertEqual(self.conn.execute('SELECT count(*) FROM '+name).fetchone()[0], 0)
        self.assertEqual(self.conn.execute('SELECT value FROM settings').fetchone()[0], '10')
        self.assertEqual(db.snapshot_state(self.conn), original)
        db.reset_dataset(self.conn)
        self.assertEqual(db.snapshot_state(self.conn), original)

    def test_snapshot_deterministic(self):
        self.assertEqual(db.snapshot_state(self.conn), db.snapshot_state(self.conn))
        self.assertEqual([x['id'] for x in db.snapshot_state(self.conn)['tasks']], [1,2,3,4])
