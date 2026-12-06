# Speichert Ereignisse in SQLite, mit Haltbarkeit (valid_until); Ältere bleiben bis 7 Tage nach dem Ereignis als Rückblick.
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from app.schema import Event

KEEP_DAYS = 7

DB = os.environ.get('WILDGUARD_DB') or os.path.join(
    os.path.dirname(__file__), '..', 'wildguard.db')


def now():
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
            ts TEXT, valid_until TEXT, source TEXT, props TEXT, minor INTEGER NOT NULL DEFAULT 0)''')
        c.execute('''CREATE TABLE IF NOT EXISTS results (
            key TEXT PRIMARY KEY, ts TEXT, data TEXT)''')
        cols = {r['name'] for r in c.execute('PRAGMA table_info(events)')}
        if 'valid_until' not in cols:
            # Tabelle umstellen
            c.execute('ALTER TABLE events ADD COLUMN valid_until TEXT')
            c.execute('ALTER TABLE events ADD COLUMN source TEXT')
            c.execute('DELETE FROM events WHERE valid_until IS NULL')
        if 'ended_ts' not in cols:
            c.execute('ALTER TABLE events ADD COLUMN ended_ts TEXT')
        if 'minor' not in cols:
            c.execute('ALTER TABLE events ADD COLUMN minor INTEGER NOT NULL DEFAULT 0')
        # Kaputte Zeilen löschen
        c.execute("DELETE FROM events WHERE valid_until NOT LIKE '____-__-__T__:__:__Z'")


def upsert(events):
    # Ereignisse prüfen
    rows = []
    for e in events:
        ev = e if isinstance(e, Event) else Event(**e)
        rows.append((ev.id, ev.type, ev.lat, ev.lon, ev.severity, iso(ev.ts), iso(ev.valid_until),
                     ev.source, json.dumps(ev.props), int(ev.minor)))
    init()
    with closing(conn()) as c, c:
        c.executemany('INSERT OR REPLACE INTO events (id, type, lat, lon, severity, ts, valid_until, '
                      'source, props, minor) VALUES (?,?,?,?,?,?,?,?,?,?)', rows)
    return len(rows)


def purge_expired():
    init()
    t = now()
    with closing(conn()) as c, c:
        return c.execute('DELETE FROM events WHERE ts <= ? AND COALESCE(ended_ts, valid_until) <= ?',
                         (iso(t - timedelta(days=KEEP_DAYS)), iso(t))).rowcount


def sync_source(source, keep_ids):
    # Fehlende beenden
    init()
    keep = list(keep_ids)
    t = iso(now())
    q = 'UPDATE events SET ended_ts=? WHERE source=? AND ended_ts IS NULL AND valid_until > ?'
    if keep:
        q += ' AND id NOT IN (%s)' % ','.join('?' * len(keep))
    with closing(conn()) as c, c:
        return c.execute(q, (t, source, t, *keep)).rowcount


def save_result(key, obj):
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


def get_event(event_id):
    init()
    with closing(conn()) as c:
        r = c.execute('SELECT *, COALESCE(ended_ts, valid_until) AS ended_at FROM events WHERE id=?',
                      (event_id,)).fetchone()
    return dict(r) if r else None


def list_events(type=None, minor=False):
    init()
    q = 'SELECT * FROM events WHERE valid_until > ? AND ended_ts IS NULL'
    args = [iso(now())]
    if not minor:
        q += ' AND minor=0'
    if type:
        q += ' AND type=?'
        args.append(type)
    with closing(conn()) as c:
        return [dict(r) for r in c.execute(q + ' ORDER BY ts', args)]


def list_ended(type=None, minor=False):
    init()
    t = now()
    q = ('SELECT *, COALESCE(ended_ts, valid_until) AS ended_at FROM events '
         'WHERE COALESCE(ended_ts, valid_until) <= ? AND ts > ?')
    args = [iso(t), iso(t - timedelta(days=KEEP_DAYS))]
    if not minor:
        q += ' AND minor=0'
    if type:
        q += ' AND type=?'
        args.append(type)
    with closing(conn()) as c:
        return [dict(r) for r in c.execute(q + ' ORDER BY ended_at DESC', args)]
