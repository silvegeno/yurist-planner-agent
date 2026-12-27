"""Проверки предложенного плана и подтверждения."""
import json
from .rules import find_feasible_plan, validate_slots


def validate_plan(payload, snapshot):
    if not isinstance(payload, dict):
        return ['План должен быть объектом']
    errors = []
    if set(payload) - {'summary', 'placements', 'unplaced', 'remarks'}:
        errors.append('План содержит лишние поля')
    if not isinstance(payload.get('summary'), str) or not payload['summary'].strip():
        errors.append('Описание плана не должно быть пустым')
    if 'remarks' in payload and (not isinstance(payload['remarks'], list) or any(not isinstance(x, str) for x in payload['remarks'])):
        errors.append('Замечания должны быть списком строк')
    placements, unplaced = payload.get('placements'), payload.get('unplaced')
    if not isinstance(placements, list):
        errors.append('Размещения должны быть списком')
        placements = []
    if not isinstance(unplaced, list):
        errors.append('Неразмещённые задачи должны быть списком')
        unplaced = []
    ids, seen = {t['id'] for t in snapshot['tasks']}, set()
    for name, entries, keys in (('Размещение', placements, {'task_id', 'start_time', 'end_time', 'reason'}), ('Неразмещённая задача', unplaced, {'task_id', 'reason'})):
        for entry in entries:
            if not isinstance(entry, dict):
                errors.append(f'{name}: ожидается объект')
                continue
            if set(entry) != keys:
                errors.append(f'{name}: отсутствуют или добавлены лишние поля')
            tid = entry.get('task_id')
            if type(tid) is not int or tid not in ids:
                errors.append(f'{name}: неизвестная задача')
            elif tid in seen:
                errors.append(f'Задача {tid} повторяется')
            else:
                seen.add(tid)
            if not isinstance(entry.get('reason'), str) or not entry['reason'].strip():
                errors.append(f'{name}: причина не должна быть пустой')
    if seen != ids:
        errors.append('План должен включать все задачи ровно по одному разу')
    errors.extend(validate_slots(placements, snapshot))
    if unplaced:
        example = find_feasible_plan(snapshot)
        if example is not None:
            errors.append(f'Все задачи можно разместить, например {example}: unplaced запрещён')
    return errors


def validate_apply(plan_row, snapshot, current):
    errors = []
    if plan_row['status'] != 'ожидает подтверждения':
        errors.append('План не ожидает подтверждения')
    if plan_row['sandbox_ok'] != 1:
        errors.append('План не прошёл проверку на копии данных')
    if snapshot != current:
        errors.append('Данные изменились после подготовки плана: план устарел')
    try:
        payload = json.loads(plan_row['payload_json'])
    except (KeyError, TypeError, ValueError):
        errors.append('Некорректный план')
    else:
        errors.extend(validate_plan(payload, current))
    return errors
