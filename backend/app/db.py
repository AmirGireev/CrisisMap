# Speichert Ereignisse dauerhaft in Postgres (DATABASE_URL), mit Haltbarkeit (valid_until); Ältere bleiben bis 7 Tage als Rückblick.
import atexit
import json
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.schema import Event

KEEP_DAYS = 7

_pool = None
_pool_url = None
_lock = threading.Lock()
_ready = set()


def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def _url():
    url = os.environ.get('DATABASE_URL')
    if not url:
        raise RuntimeError('DATABASE_URL fehlt (siehe docker-compose.yml)')
    return url


def _get_pool(url):
    # Verbindungen wiederverwenden
    global _pool, _pool_url
    with _lock:
        if _pool is not None and _pool_url != url:
            _pool.close()
            _pool = None
            _ready.clear()
        if _pool is None:
            _pool = ConnectionPool(url, min_size=1, max_size=4, timeout=30, max_idle=240, open=True,
                                   kwargs={'row_factory': dict_row, 'prepare_threshold': None},
                                   check=ConnectionPool.check_connection)
            _pool_url = url
        return _pool


@contextmanager
def session():
    with _get_pool(_url()).connection() as c:
        yield c


def close_pool():
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None
        _ready.clear()


atexit.register(close_pool)


def init():
    # Nur einmal pro Start
    url = _url()
    if url in _ready:
        return
    with session() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, type TEXT, lat DOUBLE PRECISION, lon DOUBLE PRECISION, severity DOUBLE PRECISION,
            ts TEXT, valid_until TEXT, source TEXT, props TEXT, minor INTEGER NOT NULL DEFAULT 0, ended_ts TEXT)''')
        c.execute('CREATE TABLE IF NOT EXISTS results (key TEXT PRIMARY KEY, ts TEXT, data TEXT)')
        c.execute('CREATE INDEX IF NOT EXISTS events_ts ON events (ts)')
    _ready.add(url)


# Neu gesehen = aktiv
UPSERT_EVENT = ('INSERT INTO events (id, type, lat, lon, severity, ts, valid_until, source, props, minor) '
                'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO UPDATE SET type=excluded.type, '
                'lat=excluded.lat, lon=excluded.lon, severity=excluded.severity, ts=excluded.ts, '
                'valid_until=excluded.valid_until, source=excluded.source, props=excluded.props, '
                'minor=excluded.minor, ended_ts=NULL')


def upsert(events):
    # Ereignisse prüfen
    rows = []
    for e in events:
        ev = e if isinstance(e, Event) else Event(**e)
        rows.append((ev.id, ev.type, ev.lat, ev.lon, ev.severity, iso(ev.ts), iso(ev.valid_until),
                     ev.source, json.dumps(ev.props), int(ev.minor)))
    init()
    with session() as c, c.cursor() as cur:
        cur.executemany(UPSERT_EVENT, rows)
    return len(rows)


# Nach 7 Tagen löschen
def purge_expired():
    init()
    t = now()
    with session() as c:
        return c.execute('DELETE FROM events WHERE ts <= %s AND COALESCE(ended_ts, valid_until) <= %s',
                         (iso(t - timedelta(days=KEEP_DAYS)), iso(t))).rowcount


def sync_source(source, keep_ids):
    # Fehlende beenden
    init()
    keep = list(keep_ids)
    t = iso(now())
    q = 'UPDATE events SET ended_ts=%s WHERE source=%s AND ended_ts IS NULL AND valid_until > %s'
    if keep:
        q += ' AND id NOT IN (%s)' % ','.join(['%s'] * len(keep))
    with session() as c:
        return c.execute(q, (t, source, t, *keep)).rowcount


def save_result(key, obj):
    init()
    with session() as c:
        c.execute('INSERT INTO results (key, ts, data) VALUES (%s,%s,%s) '
                  'ON CONFLICT (key) DO UPDATE SET ts=excluded.ts, data=excluded.data',
                  (key, iso(now()), json.dumps(obj)))


def load_result(key):
    init()
    with session() as c:
        r = c.execute('SELECT ts, data FROM results WHERE key=%s', (key,)).fetchone()
    if not r:
        return None
    return datetime.fromisoformat(r['ts'].replace('Z', '+00:00')), json.loads(r['data'])


def get_event(event_id):
    init()
    with session() as c:
        return c.execute('SELECT *, COALESCE(ended_ts, valid_until) AS ended_at FROM events WHERE id=%s',
                         (event_id,)).fetchone()


def list_events(type=None, minor=False):
    init()
    q = 'SELECT * FROM events WHERE valid_until > %s AND ended_ts IS NULL'
    args = [iso(now())]
    if not minor:
        q += ' AND minor=0'
    if type:
        q += ' AND type=%s'
        args.append(type)
    with session() as c:
        return c.execute(q + ' ORDER BY ts', args).fetchall()


# Rückblick
def list_ended(type=None, minor=False):
    init()
    t = now()
    q = ('SELECT *, COALESCE(ended_ts, valid_until) AS ended_at FROM events '
         'WHERE COALESCE(ended_ts, valid_until) <= %s AND ts > %s')
    args = [iso(t), iso(t - timedelta(days=KEEP_DAYS))]
    if not minor:
        q += ' AND minor=0'
    if type:
        q += ' AND type=%s'
        args.append(type)
    with session() as c:
        return c.execute(q + ' ORDER BY ended_at DESC', args).fetchall()
