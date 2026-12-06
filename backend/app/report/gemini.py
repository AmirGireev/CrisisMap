# Hilfen für die KI-Texte: Namen säubern, Flächen und Zeiten aufbereiten, Gemini aufrufen und die Antwort prüfen.
import math
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

# Grenzen für KI-Text
MAX_SENTENCES = 6
MAX_CHARS = 900
TIMEOUT_MS = 20_000
SOURCE_TZ = ZoneInfo('Europe/Lisbon')


def _name(value):
    # Namen säubern
    text = re.sub(r"[^\w\s\-'.,()/]", '', str(value or ''))
    return re.sub(r'\s+', ' ', text).strip()[:60]


def _km2(geom):
    return geom.area * 111.32 ** 2 * math.cos(math.radians(geom.centroid.y))


def _round(v):
    return round(v) if v >= 10 else round(v, 1)


def _local_time(iso):
    try:
        return datetime.fromisoformat(iso.replace('Z', '+00:00')).astimezone(SOURCE_TZ).strftime('%H:%M')
    except (AttributeError, ValueError):
        return None


# Früheste je Gebiet
def earliest_alerts(alerts):
    first = {}
    for a in alerts:
        cur = first.get(a['area_code'])
        if cur is None or a['hours'] < cur['hours']:
            first[a['area_code']] = a
    return sorted(first.values(), key=lambda a: (a['hours'], a['area_name']))


def alert_rows(alerts):
    return [{'area': _name(a['area_name']), 'code': _name(a['area_code']),
             'may_be_reached_within_hours': a['hours']} for a in alerts]


def _numbers(text):
    return [float(x) for x in re.findall(r'\d+(?:\.\d+)?', text)]


def _check_ai(text, facts_json):
    # KI-Text prüfen
    if not text:
        return None
    text = re.sub(r'[*#`_>\[\]]', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    if not text or re.search(r'https?:|www\.', text, re.I):
        return None
    # Nur bekannte Zahlen
    known = _numbers(facts_json)
    for x in _numbers(text):
        if not any(abs(x - k) <= max(0.5, 0.05 * k) for k in known):
            return None
    text = ' '.join(re.split(r'(?<=[.!?])\s+', text)[:MAX_SENTENCES])
    return text if len(text) <= MAX_CHARS else None


def _ask(client, model, system, contents, max_tokens):
    from google.genai import types
    extra = {'thinking_config': types.ThinkingConfig(thinking_budget=0)} if '2.5-flash' in model else {}
    r = client.models.generate_content(
        model=model, contents=contents,
        config=types.GenerateContentConfig(system_instruction=system, temperature=0.2,
                                           max_output_tokens=max_tokens, **extra))
    return r.text


# Hauptmodell, dann Ersatz
def call_gemini(system, contents, max_tokens=1024):
    key = (os.environ.get('GEMINI_API_KEY') or '').strip()
    if not key or key == 'dein_key':
        raise RuntimeError('kein Gemini-Schlüssel')
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))
    model = (os.environ.get('GEMINI_MODEL') or '').strip() or 'gemini-2.5-flash'
    fallback = (os.environ.get('GEMINI_FALLBACK_MODEL') or '').strip()
    try:
        return _ask(client, model, system, contents, max_tokens)
    except Exception as e:
        if not fallback or fallback == model:
            raise
        print('Gemini-Hauptmodell fehlgeschlagen -', type(e).__name__, str(e)[:300], '- nehme', fallback)
        return _ask(client, fallback, system, contents, max_tokens)
