import copy
import json
import unittest
from app import db, guard, rules


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.s = db.snapshot_state(self.conn)
        plan = rules.find_feasible_plan(self.s)
        self.p = {'summary':'План', 'placements':[{'task_id':k,'start_time':v[0],'end_time':v[1],'reason':'Причина'} for k,v in sorted(plan.items())], 'unplaced':[], 'remarks':[]}

    def test_valid(self):
        self.assertEqual(guard.validate_plan(self.p, self.s), [])

    def check_bad(self, mutate):
        p = copy.deepcopy(self.p)
        mutate(p)
        self.assertTrue(guard.validate_plan(p, self.s))

    def test_event_overlap(self):
        self.check_bad(lambda p: p['placements'][0].update(start_time='10:00',end_time='11:30'))

    def test_task_overlap(self):
        self.check_bad(lambda p: p['placements'][1].update(start_time=p['placements'][0]['start_time'],end_time='13:00'))

    def test_duration(self):
        self.check_bad(lambda p: p['placements'][0].update(end_time='12:00'))

    def test_due(self):
        self.check_bad(lambda p: p['placements'][0].update(start_time='11:45',end_time='13:15'))

    def test_workday(self):
        self.check_bad(lambda p: p['placements'][0].update(start_time='08:00',end_time='09:30'))

    def test_unknown(self):
        self.check_bad(lambda p: p['placements'][0].update(task_id=999))

    def test_duplicate(self):
        self.check_bad(lambda p: p['placements'].append(copy.deepcopy(p['placements'][0])))

    def test_missing(self):
        self.check_bad(lambda p: p['placements'].pop())

    def test_unplaced_when_feasible(self):
        def change(p):
            item = p['placements'].pop()
            p['unplaced'].append({'task_id':item['task_id'],'reason':'Не помещается'})
        self.check_bad(change)

    def test_empty_reason(self):
        self.check_bad(lambda p: p['placements'][0].update(reason='  '))

    def test_extra_key(self):
        self.check_bad(lambda p: p.update(date='2027-01-18'))

    def test_empty_summary(self):
        self.check_bad(lambda p: p.update(summary=''))

    def test_bad_structure(self):
        self.assertTrue(guard.validate_plan(None, self.s))
        self.check_bad(lambda p: p.update(remarks=[1]))
        self.check_bad(lambda p: p['placements'].append(None))

    def test_apply_checks(self):
        row = {'status':'ожидает подтверждения','sandbox_ok':1,'payload_json':json.dumps(self.p)}
        self.assertEqual(guard.validate_apply(row,self.s,self.s), [])
        self.assertTrue(guard.validate_apply({**row,'status':'применён'},self.s,self.s))
        self.assertTrue(guard.validate_apply({**row,'sandbox_ok':0},self.s,self.s))
        changed = copy.deepcopy(self.s)
        changed['tasks'][0]['title'] = 'Изменено'
        self.assertTrue(guard.validate_apply(row,self.s,changed))
        self.assertTrue(guard.validate_apply({**row,'payload_json':'{}'},self.s,self.s))

    def test_unplaced_allowed_if_impossible(self):
        db.add_task(self.conn,'Срочный расчёт',60,'Высокий','13:00',self.s['date'])
        db.add_task(self.conn,'Правки заказчика',60,'Высокий','18:00',self.s['date'])
        s = db.snapshot_state(self.conn)
        p = copy.deepcopy(self.p)
        p['unplaced'] = [{'task_id':5,'reason':'Нет места'},{'task_id':6,'reason':'Нет места'}]
        self.assertEqual(guard.validate_plan(p,s), [])
