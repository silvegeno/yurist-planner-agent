import json

class FakeLLM:
    def __init__(self, scenario):
        self.scenario = list(scenario)
        self.calls = 0
        self.histories = []
    def chat(self, messages, tools):
        self.calls += 1
        self.histories.append(json.loads(json.dumps(messages)))
        item = self.scenario.pop(0)
        if isinstance(item, Exception): raise item
        return item

def call(name, args, call_id='call_1'):
    return {'message': {'role': 'assistant', 'content': None, 'tool_calls': [{'id': call_id, 'type': 'function', 'function': {'name': name, 'arguments': args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)}}]}, 'usage': {'total_tokens': 10, 'cost': 0}}
