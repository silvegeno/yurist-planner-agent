import json
import time
import unittest
import uuid
from pathlib import Path
from urllib import request, error

from app import db, scheduler, tools
from fake_llm import call
from server import create_server


PLAN = {'summary': 'План дня', 'remarks': [], 'unplaced': [], 'placements': [
    {'task_id': 1, 'start_time': '11:00', 'end_time': '12:30', 'reason': 'До срока'},
    {'task_id': 2, 'start_time': '15:00', 'end_time': '17:00', 'reason': 'После встречи'},
    {'task_id': 3, 'start_time': '09:00', 'end_time': '09:30', 'reason': 'Свободное окно'},
    {'task_id': 4, 'start_time': '17:00', 'end_time': '18:00', 'reason': 'Свободное окно'},
]}


class Fake:
    def chat(self, messages, schemas):
        if schemas[0]['function']['name'] == 'test': return call('test', {})
        return call('submit_plan', {'plan': PLAN})


class ApiTests(unittest.TestCase):
    def setUp(self):
        directory = Path(__file__).parent / 'tmp'
        directory.mkdir(exist_ok=True)
        self.path = directory / (uuid.uuid4().hex + '.sqlite')
        self.server, self.thread = create_server(0, self.path, Fake)
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.path.unlink(missing_ok=True)

    def get(self, url):
        with request.urlopen(self.base + url) as response: return response.status, response.read()

    def post(self, url, data=None):
        req = request.Request(self.base + url, data=json.dumps(data or {}).encode(), headers={'Content-Type': 'application/json'})
        try: response = request.urlopen(req)
        except error.HTTPError as exc: response = exc
        with response: return response.status, json.loads(response.read())

    def state(self): return json.loads(self.get('/api/state')[1])

    def wait_plan(self):
        for _ in range(100):
            s = self.state()
            if s['plan']: return s
            time.sleep(.02)
        self.fail('План не появился')

    def test_page(self):
        status, body = self.get('/')
        self.assertEqual(status, 200)
        for word in ('Задачи', 'Календарь', 'Поручение', 'Расписание'): self.assertIn(word, body.decode())

    def test_state(self):
        s = self.state()
        self.assertEqual(s['prompt_example'], tools.PROMPT_TEXT)
        self.assertEqual(len(s['prompt_examples']), 3)
        self.assertEqual(s['plan_date'], '2027-01-18')
        self.assertTrue(s['workday']); self.assertTrue(s['timezone'])
        self.assertEqual((len(s['tasks']), len(s['events'])), (4, 3))

    def test_tasks_limits_reset(self):
        item = {'title': 'Задача', 'duration_min': 30, 'priority': 'Высокий', 'due_time': '18:00'}
        self.assertEqual(self.post('/api/tasks', item)[0], 201)
        self.assertEqual(self.post('/api/tasks', {**item, 'title': ''})[0], 400)
        self.assertEqual(self.post('/api/tasks', {**item, 'due_time': '19:00'})[0], 400)
        self.assertEqual(self.post('/api/limits', {'limit': 20})[1]['limit'], 20)
        self.assertEqual(self.post('/api/limits', {'limit': 0})[0], 400)
        self.assertTrue(self.post('/api/reset')[1]['ok'])
        self.assertEqual(len(self.state()['tasks']), 4)
        self.assertEqual(self.state()['limit'], 10)

    def test_schedule_duplicate(self):
        self.assertTrue(self.post('/api/schedule', {'run_at': '2099-01-01T10:00'})[1]['ok'])
        self.assertFalse(self.post('/api/schedule', {'run_at': '2099-01-01T10:00'})[1]['ok'])

    def test_confirm(self):
        self.assertEqual(self.post('/api/run', {'prompt': ''})[0], 400)
        self.assertTrue(self.post('/api/run', {'prompt': 'План'})[1]['ok'])
        s = self.wait_plan(); self.assertEqual(s['plan']['status'], 'ожидает подтверждения')
        self.assertEqual(len(s['plan']['diff']['new']), 4); self.assertEqual(s['plan']['diff']['kept'], [])
        self.assertEqual(self.post('/api/run', {'prompt': 'Ещё'})[0], 409)
        self.assertTrue(self.post('/api/plan/%s/confirm' % s['plan']['id'], {'version': s['plan']['version']})[1]['ok'])
        s = self.state(); self.assertEqual(s['plan']['status'], 'применён'); self.assertEqual(len(s['placements']), 4); self.assertTrue(s['verify']['ok'])
        self.assertTrue(json.loads(self.get('/api/journal?run_id=%s' % s['run']['id'])[1])['journal'])

    def test_reject(self):
        self.post('/api/run', {'prompt': 'План'}); s = self.wait_plan()
        self.assertTrue(self.post('/api/plan/%s/reject' % s['plan']['id'])[1]['ok'])
        self.assertEqual(self.state()['placements'], [])

    def test_schedule_busy(self):
        self.post('/api/run', {'prompt': 'План'}); self.wait_plan()
        self.post('/api/schedule', {'run_at': '2000-01-01T00:00'})
        scheduler.tick(now_iso='2000-01-01T00:00', db_path=self.path, llm=Fake())
        self.assertEqual(self.state()['schedule'][0]['status'], 'error')

    def test_static_assets(self):
        for path in ('/app.js', '/style.css'):
            self.assertEqual(self.get(path)[0], 200)

    def test_reset_blocked_by_active_run(self):
        self.post('/api/run', {'prompt': 'План'}); self.wait_plan()
        status, result = self.post('/api/reset')
        self.assertEqual(status, 409); self.assertIn('дождитесь решения', result['message'])

    def test_invalid_schedule(self):
        self.assertEqual(self.post('/api/schedule', {'run_at': 'не дата'})[0], 400)
        self.assertEqual(self.state()['schedule'], [])

    def test_continue_wrong_status(self):
        self.post('/api/run', {'prompt': 'План'}); s = self.wait_plan()
        self.assertEqual(self.post('/api/run/%s/continue' % s['run']['id'])[0], 409)

    def test_answer_without_question(self):
        self.post('/api/run', {'prompt': 'План'}); s = self.wait_plan()
        self.assertEqual(self.post('/api/run/%s/answer' % s['run']['id'], {'question_id': 1, 'answer': 'да'})[0], 400)
