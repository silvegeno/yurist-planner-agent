import json
import unittest
from pathlib import Path
from unittest.mock import patch
from app import agent, apply, db, rules, scheduler, tools
from fake_llm import FakeLLM, call

class PlannerCase(unittest.TestCase):
    def setUp(self):
        Path('tests/tmp').mkdir(exist_ok=True)
        self.path = Path('tests/tmp/stage2-test.sqlite')
        if self.path.exists(): self.path.unlink()
        self.conn = db.connect(self.path)
        self.snapshot = db.snapshot_state(self.conn)
        found = rules.find_feasible_plan(self.snapshot)
        self.plan = {'summary': 'План', 'placements': [{'task_id': tid, 'start_time': v[0], 'end_time': v[1], 'reason': 'Срок'} for tid, v in found.items()], 'unplaced': []}
    def tearDown(self):
        self.conn.close()
        if self.path.exists(): self.path.unlink()
    def run_plan(self):
        run = agent.create_run('План', db_path=self.path)
        result = agent.process_run(run, FakeLLM([call('submit_plan', {'plan': self.plan})]), self.path)
        return run, result, self.conn.execute('SELECT id FROM plans WHERE run_id=?', (run,)).fetchone()[0]

