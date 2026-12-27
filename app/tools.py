"""Инструменты модели и канонические тексты поручений."""
from . import db, rules

PROMPT_TEXT = 'Разбери задачи на выбранную дату и проверь календарь. Предложи план дня с учётом длительности, приоритетов и сроков. Фиксированные события не переноси. Если всё не помещается, объясни проблему и предложи решение. До моего подтверждения календарь не изменяй.'
SCHEDULE_PROMPT_TEXT = 'Проверь актуальные задачи и календарь на выбранную дату. Определи, появились ли новые задачи или изменения, из-за которых нужно пересмотреть сохранённый план. Если изменения нужны, предложи обновлённое расписание и объясни причины. Фиксированные события сохраняй. Изменения календаря подготовь для подтверждения пользователем.'
SYSTEM_PROMPT = 'Ты — помощник по планированию рабочего дня в учебном приложении. Отвечай по-русски, коротко и по делу.\nРаботай только с данными, полученными через инструменты. Не выдумывай задачи, события и время.\n\nПравила планирования (применяй буквально):\n- Рабочий день: 09:00–18:00. События календаря фиксированные: их нельзя перенести, сократить или изменить.\n- Каждая задача размещается одним непрерывным интервалом; его длина равна длительности задачи.\n- Задача должна закончиться не позже срока «завершить до» (due_time).\n- Пересечения задач с событиями и задач между собой запрещены.\n- Задачи высокого приоритета ставь раньше, если есть выбор; срок важнее приоритета.\n- Нельзя сокращать длительности, менять сроки, удалять задачи и выдумывать новые. Если всё не помещается, размести то, что помещается, остальное перечисли в unplaced с причиной и объясни, каких решений не хватает (какой срок сдвинуть или какую задачу снять).\n- Если задача уже стоит на времени и его можно сохранить — сохраняй; при пересмотре переноси только то, что мешает.\n\nПорядок работы:\n1. Вызови list_tasks и get_calendar. При необходимости проверь интервалы через check_intervals.\n2. Составь план: placements (все размещаемые задачи: task_id, start_time, end_time, reason), unplaced (не поместившиеся с причиной), summary, remarks.\n3. Вызови submit_plan один раз. Если вернулись ошибки — исправь план и вызови submit_plan снова.\n4. После успешного submit_plan остановись: запись выполнит код только после подтверждения пользователя. Никогда не пиши, что календарь уже изменён.\n5. Если поручение — проверка по расписанию и пересматривать нечего (все задачи размещены, ограничения выполнены), вызови report_no_changes с текстом «План актуален, перепланирование не требуется».\n6. Вопрос через ask_user задавай только тогда, когда без решения пользователя нельзя завершить поручение (например, задач больше, чем времени, и нужно выбрать, что снять или какой срок сдвинуть).'
PROMPT_EXAMPLES = [
    {'title': 'Стандартное поручение', 'text': PROMPT_TEXT},
    {'title': 'Проверить план после изменений', 'text': SCHEDULE_PROMPT_TEXT},
    {'title': 'Разбери день коротко', 'text': 'Посмотри задачи и календарь на учебный день и предложи план: что во сколько ставишь и почему. Фиксированные события не трогай. Если что-то не помещается — скажи об этом и дождись моего подтверждения.'},
]
READ_TOOLS = ('list_tasks', 'get_calendar', 'check_intervals')

def obj(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}

string = {'type': 'string'}
slot = obj({'task_id': {'type': 'integer'}, 'start_time': string, 'end_time': string}, ('task_id', 'start_time', 'end_time'))
placement = obj({**slot['properties'], 'reason': string}, ('task_id', 'start_time', 'end_time', 'reason'))
unplaced = obj({'task_id': {'type': 'integer'}, 'reason': string}, ('task_id', 'reason'))
plan = obj({'summary': string, 'placements': {'type': 'array', 'items': placement}, 'unplaced': {'type': 'array', 'items': unplaced}, 'remarks': {'type': 'array', 'items': string}}, ('summary', 'placements', 'unplaced'))
_specs = {
    'list_tasks': obj({}), 'get_calendar': obj({}),
    'check_intervals': obj({'placements': {'type': 'array', 'items': slot}}, ('placements',)),
    'submit_plan': obj({'plan': plan}, ('plan',)),
    'report_no_changes': obj({'message': string}, ('message',)),
    'ask_user': obj({'question': string, 'options': {'type': 'array', 'items': string, 'minItems': 2, 'maxItems': 5}}, ('question', 'options')),
}
_descriptions = {
    'list_tasks': 'Получить все задачи учебного дня с отметкой, куда уже поставлены',
    'get_calendar': 'Прочитать события календаря, рабочее окно и размещения задач',
    'check_intervals': 'Проверить предложенные интервалы задач без записи',
    'submit_plan': 'Передать полный план: placements, unplaced, summary, remarks',
    'report_no_changes': 'Сообщить при проверке по расписанию, что план актуален',
    'ask_user': 'Задать вопрос пользователю с вариантами ответа',
}
TOOL_SCHEMAS = [{'type': 'function', 'function': {'name': name, 'description': _descriptions[name], 'parameters': spec}} for name, spec in _specs.items()]

def execute_read_tool(name, args, conn):
    snapshot = db.snapshot_state(conn)
    if name == 'list_tasks':
        placed = {p['task_id']: {'start_time': p['start_time'], 'end_time': p['end_time']} for p in snapshot['placements']}
        return {'tasks': [{**t, 'placed': placed.get(t['id'])} for t in snapshot['tasks']]}
    if name == 'get_calendar':
        titles = {t['id']: t['title'] for t in snapshot['tasks']}
        return {k: snapshot[k] for k in ('date', 'workday', 'events')} | {'placements': [{**p, 'title': titles[p['task_id']]} for p in snapshot['placements']]}
    if name == 'check_intervals':
        errors = rules.validate_slots(args['placements'], snapshot)
        return {'ok': False, 'errors': errors} if errors else {'ok': True}
    raise ValueError('Неизвестный инструмент: ' + name)
