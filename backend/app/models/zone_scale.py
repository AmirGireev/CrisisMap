# Liest die zwei Tempo-Faktoren: wahrscheinliche Zone (Grundtempo) und mögliche Zone (schneller).
import json
import os

FILE = os.environ.get('ZONE_SCALES_FILE') or os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'validation', 'zone_scales.json')


def load(path=None):
    try:
        with open(path or FILE, encoding='utf-8') as f:
            raw = json.load(f)
        likely, possible = float(raw['likely']), float(raw['possible'])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {'likely': likely, 'possible': possible} if 0 < likely <= 10 and 0 < possible <= 20 else None


SCALES = load()


# Faktoren (ohne Datei 1,0)
def scales(loaded=None):
    s = loaded or SCALES
    return (s['likely'], s['possible']) if s else (1.0, 1.0)
