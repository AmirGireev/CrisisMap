# Speichert Ereignisse in SQLite, mit Haltbarkeit (valid_until) und automatischem Aufräumen.
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from app.schema import Event

DB = os.environ.get('WILDGUARD_DB') or os.path.join(
    os.path.dirname(__file__), '..', 'wildguard.db')


def now():
    # Eigene Funktion, damit Tests eine künstliche Uhrzeit setzen können
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init():
    with closing(conn()) as c, c:
        c.execute('''CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, type TEXT, lat REAL, lon REAL, severity REAL,
            ts TEXT, valid_until TEXT, source TEXT, props TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS results (
            key TEXT PRIMARY KEY, ts TEXT, data TEXT)''')
        cols = {r['name'] for r in c.execute('PRAGMA table_info(events)')}
        if 'valid_until' not in cols:
            # Alte Tabelle ohne Haltbarkeit: Spalten ergänzen, alte Zeilen sind nicht mehr gültig
            c.execute('ALTER TABLE events ADD COLUMN valid_until TEXT')
            c.execute('ALTER TABLE events ADD COLUMN source TEXT')
            c.execute('DELETE FROM events WHERE valid_until IS NULL')
        # Zeilen mit kaputter Gültigkeit (nicht im Format JJJJ-MM-TTThh:mm:ssZ) sind unbrauchbar
        c.execute("DELETE FROM events WHERE valid_until NOT LIKE '____-__-__T__:__:__Z'")


def upsert(events):
    # Jedes Ereignis wird gegen das Schema geprüft, danach nur als Daten gespeichert
    rows = []
    for e in events:
        ev = e if isinstance(e, Event) else Event(**e)
        rows.append((ev.id, ev.type, ev.lat, ev.lon, ev.severity, iso(ev.ts), iso(ev.valid_until),
                     ev.source, json.dumps(ev.props)))
    init()
    with closing(conn()) as c, c:
        c.executemany('INSERT OR REPLACE INTO events (id, type, lat, lon, severity, ts, valid_until, '
                      'source, props) VALUES (?,?,?,?,?,?,?,?,?)', rows)
    return len(rows)


def purge_expired():
    init()
    with closing(conn()) as c, c:
        return c.execute('DELETE FROM events WHERE valid_until <= ?', (iso(now()),)).rowcount


def sync_source(source, keep_ids):
    # Entfernt Ereignisse einer Quelle, die dort nicht mehr aktiv geführt werden
    init()
    keep = list(keep_ids)
    with closing(conn()) as c, c:
        q = 'DELETE FROM events WHERE source=?' + (
            ' AND id NOT IN (%s)' % ','.join('?' * len(keep)) if keep else '')
        return c.execute(q, (source, *keep)).rowcount


def save_result(key, obj):
    # Vorberechnete Ergebnisse (Zonen, Orts-Warnungen) als JSON ablegen
    init()
    with closing(conn()) as c, c:
        c.execute('INSERT OR REPLACE INTO results (key, ts, data) VALUES (?,?,?)',
                  (key, iso(now()), json.dumps(obj)))


def load_result(key):
    init()
    with closing(conn()) as c:
        r = c.execute('SELECT ts, data FROM results WHERE key=?', (key,)).fetchone()
    if not r:
        return None
    return datetime.fromisoformat(r['ts'].replace('Z', '+00:00')), json.loads(r['data'])


def list_events(type=None):
    # Nur gültige Ereignisse, abgelaufene werden nie ausgeliefert
    init()
    q = 'SELECT * FROM events WHERE valid_until > ?' + (' AND type=?' if type else '') + ' ORDER BY ts'
    args = (iso(now()), type) if type else (iso(now()),)
    with closing(conn()) as c:
        return [dict(r) for r in c.execute(q, args)]
