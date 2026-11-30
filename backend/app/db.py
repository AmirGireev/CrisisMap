# Einfache SQLite-Datenbank für Ereignisse (Brand, Erdbeben ...). Jedes Ereignis hat
# überall dasselbe Format: id, type, lat, lon, severity, ts, props.
import json
import os
import sqlite3
from contextlib import closing

# Datei liegt im Ordner backend (nicht im Git), Pfad kann für Tests umgestellt werden
DB = os.environ.get('WILDGUARD_DB') or os.path.join(
    os.path.dirname(__file__), '..', 'wildguard.db')

REQUIRED = ('id', 'type', 'lat', 'lon', 'severity', 'ts')


def conn():
    # Öffnet die Datenbank, Zeilen sind wie Dicts lesbar
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init():
    # Legt die Tabelle an, falls sie fehlt
    with closing(conn()) as c, c:
        c.execute('''CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, type TEXT, lat REAL, lon REAL,
            severity REAL, ts TEXT, props TEXT)''')


def upsert(events):
    # Speichert Ereignisse, gleiche id wird überschrieben.
    # Externe Daten werden nur als Daten behandelt (geprüft, nie ausgeführt).
    rows = []
    for e in events:
        missing = [k for k in REQUIRED if k not in e]
        if missing:
            raise ValueError(f'Ereignis unvollständig, fehlt: {missing}')
        rows.append((str(e['id']), str(e['type']), float(e['lat']), float(e['lon']),
                     float(e['severity']), str(e['ts']), json.dumps(e.get('props', {}))))
    with closing(conn()) as c, c:
        c.executemany('INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?)', rows)
    return len(rows)
