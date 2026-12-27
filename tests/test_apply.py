import json
import unittest
from pathlib import Path
from unittest.mock import patch
from app import agent, apply, db, rules, scheduler, tools
from fake_llm import FakeLLM, call

from planner_case import PlannerCase

class ApplyTests(PlannerCase):
    def test_tool_descriptions_are_russian(self):
        descriptions = [item['function']['description'] for item in tools.TOOL_SCHEMAS]
        self.assertEqual(len(descriptions), 6)
        for description in descriptions:
            self.assertRegex(description, '[А-Яа-яЁё]')

    def test_confirm(self):
        run, _, plan = self.run_plan(); result = apply.confirm_plan(plan, db_path=self.path)
        self.assertTrue(result['ok'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM placements').fetchone()[0], 4)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM applied_ops').fetchone()[0], 4)
        self.assertEqual(self.conn.execute('SELECT ok FROM verify_results').fetchone()[0], 1)
        current = db.snapshot_state(self.conn)
        self.assertEqual(current['tasks'], self.snapshot['tasks']); self.assertEqual(current['events'], self.snapshot['events'])
    def test_repeat(self):
        _, _, plan = self.run_plan(); apply.confirm_plan(plan, db_path=self.path)
        self.assertFalse(apply.confirm_plan(plan, db_path=self.path)['ok'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM applied_ops').fetchone()[0], 4)
    def test_reject(self):
        _, _, plan = self.run_plan(); self.assertTrue(apply.reject_plan(plan, db_path=self.path)['ok'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM placements').fetchone()[0], 0)
    def test_stale(self):
        _, _, plan = self.run_plan()
        db.add_task(self.conn, 'Новая', 30, 'Высокий', '18:00', self.snapshot['date'])
        self.assertTrue(apply.confirm_plan(plan, db_path=self.path)['resume_required'])
    def test_rollback(self):
        _, _, plan = self.run_plan()
        def fail(conn, plan_id, payload, timestamp):
            apply_original(conn, plan_id, payload, timestamp); raise ValueError('сбой')
        apply_original = apply.apply_ops
        with patch('app.apply.apply_ops', side_effect=fail): self.assertFalse(apply.confirm_plan(plan, db_path=self.path)['ok'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM placements').fetchone()[0], 0)
    def test_verify_tamper(self):
        _, _, plan = self.run_plan(); apply.confirm_plan(plan, db_path=self.path)
        with self.conn: self.conn.execute("UPDATE placements SET end_time='09:01' WHERE task_id=1")
        self.assertFalse(apply.verify_after_write(self.conn, plan, self.snapshot, self.plan)['ok'])
    def test_sandbox(self):
        self.assertTrue(apply.sandbox_preview(self.plan, self.snapshot, self.path)['ok'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM placements').fetchone()[0], 0)

    def prepare_unplaced(self, remove_existing=True):
        _, _, first = self.run_plan()
        self.assertTrue(apply.confirm_plan(first, db_path=self.path)['ok'])
        for title, due in [('Срочный расчёт', '13:00'), ('Правки заказчика', '18:00')]:
            db.add_task(self.conn, title, 60, 'Высокий', due, self.snapshot['date'])
        snapshot = db.snapshot_state(self.conn)
        removed = 4 if remove_existing else 6
        subset = dict(snapshot, tasks=[t for t in snapshot['tasks'] if t['id'] != removed])
        found = rules.find_feasible_plan(subset)
        self.assertIsNotNone(found)
        plan = {'summary': 'Не хватает времени', 'placements': [
            {'task_id': tid, 'start_time': v[0], 'end_time': v[1], 'reason': 'Срок'}
            for tid, v in found.items()], 'unplaced': [{'task_id': removed, 'reason': 'Не хватает времени'}],
            'remarks': ['Требуется решение']}
        run = agent.create_run('Перепланировать', db_path=self.path)
        agent.process_run(run, FakeLLM([call('submit_plan', {'plan': plan})]), self.path)
        row = self.conn.execute('SELECT id FROM plans WHERE run_id=?', (run,)).fetchone()
        self.assertIsNotNone(row)
        return run, row[0], plan, snapshot, removed

    def test_unplaced_removes_existing_placement(self):
        run, plan_id, plan, snapshot, removed = self.prepare_unplaced()
        preview = apply.sandbox_preview(plan, snapshot, self.path)
        self.assertTrue(preview['ok'])
        self.assertEqual(db.snapshot_state(self.conn), snapshot)
        result = apply.confirm_plan(plan_id, db_path=self.path)
        self.assertTrue(result['ok'])
        row = next(r for r in result['report']['rows'] if r['task_id'] == removed)
        self.assertIsNotNone(row['was'])
        self.assertIsNone(row['expected']); self.assertIsNone(row['actual']); self.assertTrue(row['ok'])
        self.assertIsNone(self.conn.execute('SELECT 1 FROM placements WHERE task_id=?', (removed,)).fetchone())
        op = self.conn.execute('SELECT old_start,old_end,new_start,new_end FROM applied_ops WHERE plan_id=? AND task_id=?', (plan_id, removed)).fetchone()
        self.assertEqual(tuple(op), (row['was']['start_time'], row['was']['end_time'], None, None))
        self.assertEqual(self.conn.execute('SELECT ok FROM verify_results WHERE plan_id=?', (plan_id,)).fetchone()[0], 1)
        current = db.snapshot_state(self.conn)
        self.assertEqual(current['events'], snapshot['events'])
        self.assertFalse(rules.validate_slots(current['placements'], current))
        self.assertEqual(self.conn.execute('SELECT outcome FROM runs WHERE id=?', (run,)).fetchone()[0], 'Применено операций: 6 из 6; события не изменены')
        before = self.conn.execute('SELECT count(*) FROM applied_ops').fetchone()[0]
        self.assertFalse(apply.confirm_plan(plan_id, db_path=self.path)['ok'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM applied_ops').fetchone()[0], before)
        self.assertEqual(len(db.snapshot_placements(self.conn)), 5)

    def test_unplaced_without_existing_placement_has_no_operation(self):
        run, plan_id, plan, snapshot, removed = self.prepare_unplaced(False)
        self.assertTrue(apply.sandbox_preview(plan, snapshot, self.path)['ok'])
        self.assertTrue(apply.confirm_plan(plan_id, db_path=self.path)['ok'])
        self.assertIsNone(self.conn.execute('SELECT 1 FROM applied_ops WHERE plan_id=? AND task_id=?', (plan_id, removed)).fetchone())
        self.assertEqual(self.conn.execute('SELECT outcome FROM runs WHERE id=?', (run,)).fetchone()[0], 'Применено операций: 5 из 5; события не изменены')

    def test_unplaced_removal_rolls_back_on_failure(self):
        _, plan_id, _, _, removed = self.prepare_unplaced()
        before_placements = db.snapshot_placements(self.conn)
        before_ops = [tuple(row) for row in self.conn.execute('SELECT * FROM applied_ops ORDER BY plan_id, task_id')]
        original = apply.apply_ops
        def fail(conn, plan_id, payload, timestamp):
            original(conn, plan_id, payload, timestamp)
            self.assertIsNone(conn.execute('SELECT 1 FROM placements WHERE task_id=?', (removed,)).fetchone())
            raise ValueError('сбой снятия')
        with patch('app.apply.apply_ops', side_effect=fail):
            self.assertFalse(apply.confirm_plan(plan_id, db_path=self.path)['ok'])
        self.assertEqual(db.snapshot_placements(self.conn), before_placements)
        self.assertEqual([tuple(row) for row in self.conn.execute('SELECT * FROM applied_ops ORDER BY plan_id, task_id')], before_ops)

