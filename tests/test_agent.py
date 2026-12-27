import json
import unittest
from pathlib import Path
from unittest.mock import patch
from app import agent, apply, db, rules, scheduler, tools
from fake_llm import FakeLLM, call

from planner_case import PlannerCase

class AgentTests(PlannerCase):
    def test_submit(self):
        run, result, plan = self.run_plan()
        self.assertEqual(result['status'], 'ожидает подтверждения')
        self.assertEqual(self.conn.execute('SELECT sandbox_ok FROM plans WHERE id=?', (plan,)).fetchone()[0], 1)
    def test_guard_repair(self):
        bad = {**self.plan, 'summary': ''}
        fake = FakeLLM([call('submit_plan', {'plan': bad}), call('submit_plan', {'plan': self.plan})])
        run = agent.create_run('План', db_path=self.path)
        self.assertTrue(agent.process_run(run, fake, self.path)['ok'])
        self.assertFalse(json.loads(fake.histories[1][-1]['content'])['ok'])
    def test_no_changes_rejected(self):
        fake = FakeLLM([call('report_no_changes', {'message': 'Актуально'}), call('submit_plan', {'plan': self.plan})])
        run = agent.create_run('Проверка', kind='schedule', db_path=self.path)
        agent.process_run(run, fake, self.path)
        self.assertFalse(json.loads(fake.histories[1][-1]['content'])['ok'])
    def test_no_changes_accepted(self):
        _, _, plan = self.run_plan(); apply.confirm_plan(plan, db_path=self.path)
        run = agent.create_run('Проверка', kind='schedule', db_path=self.path)
        result = agent.process_run(run, FakeLLM([call('report_no_changes', {'message': 'Актуально'})]), self.path)
        self.assertEqual(result['status'], 'завершён')
        self.assertEqual(self.conn.execute('SELECT outcome FROM runs WHERE id=?', (run,)).fetchone()[0], 'Актуально')
    def test_limit_continue(self):
        with self.conn: self.conn.execute("UPDATE settings SET value='2'")
        fake = FakeLLM([call('list_tasks', {}), call('get_calendar', {}), call('submit_plan', {'plan': self.plan})])
        run = agent.create_run('План', db_path=self.path)
        self.assertEqual(agent.process_run(run, fake, self.path)['status'], 'остановлен по лимиту')
        progress = json.loads(self.conn.execute('SELECT progress_json FROM runs WHERE id=?', (run,)).fetchone()[0])
        self.assertEqual(set(progress), {'сделано', 'осталось'})
        self.assertEqual(agent.continue_run(run, fake, self.path)['status'], 'ожидает подтверждения')
        self.assertEqual(self.conn.execute('SELECT count(*) FROM placements').fetchone()[0], 0)
    def test_ask_answer(self):
        fake = FakeLLM([call('ask_user', {'question': 'Выбор?', 'options': ['Да', 'Нет']}), call('submit_plan', {'plan': self.plan})])
        run = agent.create_run('План', db_path=self.path)
        self.assertEqual(agent.process_run(run, fake, self.path)['status'], 'ожидает ответа')
        question = self.conn.execute('SELECT id FROM questions').fetchone()[0]
        self.assertEqual(agent.answer_question(run, question, 'Да', fake, self.path)['status'], 'ожидает подтверждения')
    def test_model_error(self):
        run = agent.create_run('План', db_path=self.path)
        self.assertEqual(agent.process_run(run, FakeLLM([ValueError('Ошибка')]), self.path)['status'], 'ошибка')
    def test_tool_error(self):
        run = agent.create_run('План', db_path=self.path)
        with patch('app.agent.tools.execute_read_tool', side_effect=ValueError('Ошибка')):
            self.assertEqual(agent.process_run(run, FakeLLM([call('list_tasks', {})]), self.path)['status'], 'ошибка')
    def test_active(self):
        agent.create_run('План', db_path=self.path)
        with self.assertRaises(agent.ActiveRunError): agent.create_run('Другой', db_path=self.path)
    def test_multiple_tool_calls(self):
        first = call('list_tasks', {})
        first['message']['tool_calls'].append(call('get_calendar', {}, 'call_2')['message']['tool_calls'][0])
        fake = FakeLLM([first, call('submit_plan', {'plan': self.plan})])
        run = agent.create_run('План', db_path=self.path)
        self.assertEqual(agent.process_run(run, fake, self.path)['status'], 'ожидает подтверждения')
        self.assertEqual([m['tool_call_id'] for m in fake.histories[1][-2:]], ['call_1', 'call_2'])
    def test_resume_stale(self):
        run, _, plan = self.run_plan()
        db.add_task(self.conn, 'Новая', 30, 'Высокий', '18:00', self.snapshot['date'])
        self.assertTrue(apply.confirm_plan(plan, db_path=self.path)['resume_required'])
        fake = FakeLLM([ValueError('остановка проверки')])
        apply.resume_after_stale(run, fake, self.path)
        self.assertIn('сформируй обновлённый план', fake.histories[0][-1]['content'])
    def test_bad_json(self):
        fake = FakeLLM([call('list_tasks', '{'), call('submit_plan', {'plan': self.plan})])
        run = agent.create_run('План', db_path=self.path)
        agent.process_run(run, fake, self.path)
        self.assertEqual(json.loads(fake.histories[1][-1]['content'])['errors'], ['не удалось разобрать аргументы'])

class ToolsTests(PlannerCase):
    def test_prompts(self):
        text = next(Path('docs').glob('*PRO-12.md')).read_text(encoding='utf-8-sig')
        block = text[text.index('### 3.4.'):text.index('### 3.6.')]
        quotes = [line[2:] for line in block.splitlines() if line.startswith('> ')]
        self.assertEqual(tools.PROMPT_TEXT, quotes[0]); self.assertEqual(tools.SCHEDULE_PROMPT_TEXT, quotes[1])
        self.assertEqual(tools.SYSTEM_PROMPT, block.split('```')[1].strip('\n'))
        self.assertEqual(tools.PROMPT_EXAMPLES[0]['text'], tools.PROMPT_TEXT); self.assertEqual(tools.PROMPT_EXAMPLES[1]['text'], tools.SCHEDULE_PROMPT_TEXT)
    def test_read_tasks(self): self.assertEqual(len(tools.execute_read_tool('list_tasks', {}, self.conn)['tasks']), 4)
    def test_read_calendar(self): self.assertEqual(len(tools.execute_read_tool('get_calendar', {}, self.conn)['events']), 3)
    def test_check_intervals(self): self.assertTrue(tools.execute_read_tool('check_intervals', {'placements': self.plan['placements']}, self.conn)['ok'])
