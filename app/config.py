"""Настройки проекта и простой загрузчик окружения."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv():
    path = ROOT / '.env'
    if os.environ.get('PLANNER_SKIP_DOTENV') == '1' or not path.exists():
        return
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        if key:
            os.environ.setdefault(key, value.strip())


load_dotenv()
PORT = int(os.environ.get('PORT', '8004'))
DB_PATH = ROOT / 'data' / 'planner.sqlite'
OPENROUTER_BASE_URL = os.environ.get('OPENROUTER_BASE_URL', 'https://openrouter.ai/api/v1')
OPENROUTER_MODEL = os.environ.get('OPENROUTER_MODEL', 'deepseek/deepseek-v4.1-flash-1214')
OPENROUTER_API_KEY = os.environ.get('OPENROUTER_API_KEY', '')
MODEL_CALLS_LIMIT = 10
TOOL_CALL_LIMIT = 40
TOKEN_LIMIT = 200000
TIME_LIMIT_SEC = 180
