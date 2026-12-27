import unittest
from app import db, rules


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.s = db.snapshot_state(self.conn)

    def test_free_windows(self):
        self.assertEqual(rules.free_intervals(self.s['events'], '09:00', '18:00'), [(540,600),(660,780),(900,1080)])

    def test_feasible_seed(self):
        plan = rules.find_feasible_plan(self.s)
        self.assertIsNotNone(plan)
        self.assertEqual(rules.validate_slots([dict(task_id=k,start_time=v[0],end_time=v[1]) for k,v in plan.items()], self.s), [])
        self.assertGreaterEqual(plan[1][0], '11:00')
        self.assertLessEqual(plan[1][1], '13:00')
        self.assertEqual(sum(t['duration_min'] for t in self.s['tasks']), 300)

    def test_urgent_feasible(self):
        db.add_task(self.conn, 'Срочный расчёт', 60, 'Высокий', '13:00', self.s['date'])
        self.assertIsNotNone(rules.find_feasible_plan(db.snapshot_state(self.conn)))

    def test_overfull(self):
        db.add_task(self.conn, 'Срочный расчёт', 60, 'Высокий', '13:00', self.s['date'])
        db.add_task(self.conn, 'Правки заказчика', 60, 'Высокий', '18:00', self.s['date'])
        self.assertIsNone(rules.find_feasible_plan(db.snapshot_state(self.conn)))

    def test_parse_format(self):
        self.assertEqual(rules.fmt_hm(rules.parse_hm('09:05')), '09:05')
        for value in ('9:00', '24:00', '12:60', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                rules.parse_hm(value)

    def test_diff(self):
        old = [dict(task_id=1,start_time='09:00',end_time='10:00'),dict(task_id=2,start_time='11:00',end_time='12:00')]
        new = [old[0],dict(task_id=2,start_time='15:00',end_time='16:00'),dict(task_id=3,start_time='16:00',end_time='17:00')]
        diff = rules.diff_plan(new, old)
        self.assertEqual([len(diff[k]) for k in ('kept','moved','new')], [1,1,1])
        self.assertEqual(diff['moved'][0]['old_start'], '11:00')

    def test_overlapping_events(self):
        events = [dict(start_time='08:00',end_time='10:00'),dict(start_time='09:30',end_time='11:00')]
        self.assertEqual(rules.free_intervals(events, '09:00', '18:00'), [(660,1080)])
