# Speichert Ereignisse dauerhaft in Postgres (DATABASE_URL) oder lokal in SQLite, mit Haltbarkeit (valid_until); Ältere bleiben bis 7 Tage als Rückblick.
import atexit
import json
import os
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone

from app.schema import Event

KEEP_DAYS = 7

DB = os.environ.get('WILDGUARD_DB') or os.path.join(
    os.path.dirname(__file__), '..', 'wildguard.db')


def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def _url():
    return os.environ.get('DATABASE_URL') or None


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


_pool = None
_pool_lock = threading.Lock()
_init_lock = threading.Lock()
_ready = set()


def _pg_pool(url):
    # Verbindungen wiederverwenden
    global _pool
    with _pool_lock:
        if _pool is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            _pool = ConnectionPool(url, min_size=1, max_size=4, timeout=30, max_idle=240,
                                   kwargs={'row_factory': dict_row, 'prepare_threshold': None}, check=ConnectionPool.check_connection, open=True)
        return _pool


class _Pg:
    # Gleiche Aufrufe wie bei SQLite
    def __init__(self, c):
        self.c = c

    def execute(self, q, args=()):
        return self.c.execute(q.replace('?', '%s'), args)

    def executemany(self, q, rows):
        with self.c.cursor() as cur:
            cur.executemany(q.replace('?', '%s'), rows)


@contextmanager
def session():
    url = _url()
    if url:
        with _pg_pool(url).connection() as c:
            yield _Pg(c)
    else:
        with closing(conn()) as c, c:
            yield c


def close_pool():
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None
        _ready.clear()


def _init_pg(c):
    c.execute('''CREATE TABLE IF NOT EXISTS events (
        id TEXT PRIMARY KEY, type TEXT, lat DOUBLE PRECISION, lon DOUBLE PRECISION, severity DOUBLE PRECISION,
        ts TEXT, valid_until TEXT, source TEXT, props TEXT, minor INTEGER NOT NULL DEFAULT 0, ended_ts TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS results (
        key TEXT PRIMARY KEY, ts TEXT, data TEXT)''')
    c.execute('CREATE INDEX IF NOT EXISTS events_ts ON events (ts)')


def init():
    url = _url()
    if url:
        # Nur einmal pro Start
        if url in _ready:
            return
        with _init_lock:
            if url not in _ready:
                with session() as c:
                    _init_pg(c)
                _ready.add(url)
        return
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


UPSERT_EVENT = ('INSERT INTO events (id, type, lat, lon, severity, ts, valid_until, source, props, minor) '
                'VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (id) DO UPDATE SET type=excluded.type, lat=excluded.lat, '
                'lon=excluded.lon, severity=excluded.severity, ts=excluded.ts, valid_until=excluded.valid_until, '
                'source=excluded.source, props=excluded.props, minor=excluded.minor, ended_ts=NULL')


def upsert(events):
    # Ereignisse prüfen
    rows = []
    for e in events:
        ev = e if isinstance(e, Event) else Event(**e)
        rows.append((ev.id, ev.type, ev.lat, ev.lon, ev.severity, iso(ev.ts), iso(ev.valid_until),
                     ev.source, json.dumps(ev.props), int(ev.minor)))
    init()
    with session() as c:
        c.executemany(UPSERT_EVENT, rows)
    return len(rows)


def purge_expired():
    init()
    t = now()
    with session() as c:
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
    with session() as c:
        return c.execute(q, (t, source, t, *keep)).rowcount


def save_result(key, obj):
    init()
    with session() as c:
        c.execute('INSERT INTO results (key, ts, data) VALUES (?,?,?) '
                  'ON CONFLICT (key) DO UPDATE SET ts=excluded.ts, data=excluded.data',
                  (key, iso(now()), json.dumps(obj)))


def load_result(key):
    init()
    with session() as c:
        r = c.execute('SELECT ts, data FROM results WHERE key=?', (key,)).fetchone()
    if not r:
        return None
    return datetime.fromisoformat(r['ts'].replace('Z', '+00:00')), json.loads(r['data'])


def get_event(event_id):
    init()
    with session() as c:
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
    with session() as c:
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
    with session() as c:
        return [dict(r) for r in c.execute(q + ' ORDER BY ended_at DESC', args)]


atexit.register(close_pool)
