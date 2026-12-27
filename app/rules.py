"""Чистые правила планирования."""
import re


def parse_hm(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{2}:[0-9]{2}', value):
        raise ValueError('Ожидается время ЧЧ:ММ')
    hour, minute = map(int, value.split(':'))
    if hour > 23 or minute > 59:
        raise ValueError('Некорректное время')
    return hour * 60 + minute


def fmt_hm(minutes):
    if type(minutes) is not int or not 0 <= minutes < 1440:
        raise ValueError('Некорректное число минут')
    return f'{minutes // 60:02d}:{minutes % 60:02d}'


def free_intervals(events, day_start, day_end):
    start = parse_hm(day_start) if isinstance(day_start, str) else day_start
    end = parse_hm(day_end) if isinstance(day_end, str) else day_end
    busy = sorted((max(start, parse_hm(e['start_time'])), min(end, parse_hm(e['end_time']))) for e in events)
    result, cursor = [], start
    for a, b in busy:
        if b <= cursor or a >= end:
            continue
        if a > cursor:
            result.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < end:
        result.append((cursor, end))
    return result


def validate_slots(placements, snapshot):
    errors, seen, intervals = [], set(), []
    tasks = {t['id']: t for t in snapshot['tasks']}
    for p in placements:
        if not isinstance(p, dict):
            errors.append('Размещение должно быть объектом')
            continue
        tid = p.get('task_id')
        if type(tid) is not int or tid not in tasks:
            errors.append('Неизвестная задача')
            continue
        if tid in seen:
            errors.append(f'Задача {tid} повторяется')
        seen.add(tid)
        try:
            start, end = parse_hm(p.get('start_time')), parse_hm(p.get('end_time'))
        except (ValueError, TypeError):
            errors.append(f'Некорректное время задачи {tid}')
            continue
        task = tasks[tid]
        if end - start != task['duration_min']:
            errors.append(f'Неверная длительность задачи {tid}')
        if start < parse_hm(snapshot['workday']['start']) or end > parse_hm(snapshot['workday']['end']):
            errors.append(f'Задача {tid} вне рабочих часов')
        if end > parse_hm(task['due_time']):
            errors.append(f'Задача {tid} заканчивается позже срока')
        if any(start < parse_hm(e['end_time']) and end > parse_hm(e['start_time']) for e in snapshot['events']):
            errors.append(f'Задача {tid} пересекается с событием')
        if any(start < b and end > a for a, b in intervals):
            errors.append(f'Задача {tid} пересекается с другой задачей')
        intervals.append((start, end))
    return errors


def find_feasible_plan(snapshot):
    windows = free_intervals(snapshot['events'], snapshot['workday']['start'], snapshot['workday']['end'])
    tasks = sorted(snapshot['tasks'], key=lambda t: (parse_hm(t['due_time']), {'Высокий': 0, 'Средний': 1, 'Низкий': 2}.get(t['priority'], 3), -t['duration_min'], t['id']))
    if sum(t['duration_min'] for t in tasks) > sum(b-a for a, b in windows):
        return None
    failed = set()
    def search(index, free):
        if index == len(tasks):
            return {}
        key = (index, tuple(free))
        if key in failed:
            return None
        task = tasks[index]
        length, due = task['duration_min'], parse_hm(task['due_time'])
        for i, (a, b) in enumerate(free):
            for start in range(((a + 4) // 5) * 5, min(b, due) - length + 1, 5):
                end = start + length
                rest = free[:i] + ([(a, start)] if a < start else []) + ([(end, b)] if end < b else []) + free[i+1:]
                result = search(index + 1, rest)
                if result is not None:
                    result[task['id']] = (fmt_hm(start), fmt_hm(end))
                    return result
        failed.add(key)
        return None
    return search(0, windows)


def diff_plan(placements, snapshot_placements):
    old = {p['task_id']: p for p in snapshot_placements}
    result = {'kept': [], 'moved': [], 'new': []}
    for p in placements:
        item = {'task_id': p['task_id'], 'start_time': p['start_time'], 'end_time': p['end_time']}
        previous = old.get(p['task_id'])
        if previous is None:
            result['new'].append(item)
        elif (previous['start_time'], previous['end_time']) == (p['start_time'], p['end_time']):
            result['kept'].append(item)
        else:
            item.update(old_start=previous['start_time'], old_end=previous['end_time'])
            result['moved'].append(item)
    return result
