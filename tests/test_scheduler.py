import json
import unittest
from pathlib import Path
from unittest.mock import patch
from app import agent, apply, db, rules, scheduler, tools
from fake_llm import FakeLLM, call

from planner_case import PlannerCase

class SchedulerTests(PlannerCase):
    def test_not_early(self):
        scheduler.create_schedule('2027-01-18T10:00', self.path)
        scheduler.tick('2027-01-18T09:59', self.path)
        self.assertEqual(self.conn.execute('SELECT status FROM schedule').fetchone()[0], 'pending')
    def test_due_once_and_persistent(self):
        scheduler.create_schedule('2027-01-18T10:00', self.path)
        scheduler.tick('2027-01-18T10:00', self.path, FakeLLM([call('submit_plan', {'plan': self.plan})]))
        scheduler.tick('2027-01-18T10:00', self.path)
        other = db.connect(self.path)
        try:
            self.assertEqual(other.execute('SELECT status FROM schedule').fetchone()[0], 'done')
            self.assertEqual(other.execute('SELECT count(*) FROM runs').fetchone()[0], 1)
        finally: other.close()
    def test_duplicate(self):
        scheduler.create_schedule('2027-01-18T10:00', self.path)
        self.assertFalse(scheduler.create_schedule('2027-01-18T10:00', self.path)['ok'])
    def test_active_run(self):
        agent.create_run('Занят', db_path=self.path); scheduler.create_schedule('2027-01-18T10:00', self.path)
        scheduler.tick('2027-01-18T10:00', self.path)
        row = self.conn.execute('SELECT * FROM schedule').fetchone()
        self.assertEqual(row['status'], 'error'); self.assertIn('Пропущен', row['error'])
    def test_invalid_date(self): self.assertFalse(scheduler.create_schedule('2027-02-30T10:00', self.path)['ok'])

