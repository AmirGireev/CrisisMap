# Gemeinsame Test-Hilfen: Wegwerf-Datenbank, eine kleine Natura-2000-Testdatei und eine falsche Web-Antwort.
import json
import os
from datetime import datetime, timedelta, timezone

import httpx
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from shapely.geometry import box, mapping

# Tests nutzen immer die Grundwerte des Modells, nie die eingestellte Datei
os.environ['MODEL_PARAMS_FILE'] = os.path.join(os.path.dirname(__file__), 'keine_werte.json')
os.environ['ZONE_SCALES_FILE'] = os.path.join(os.path.dirname(__file__), 'keine_zonen.json')

from app import db, services  # noqa: E402
from app.protected import natura as natura_mod  # noqa: E402

AREA_A = box(-8.05, 39.75, -7.85, 39.95)
AREA_B = box(-6.9, 41.0, -6.7, 41.2)


@pytest.fixture
def natura(tmp_path, monkeypatch):
    f = tmp_path / 'natura.geojson'
    f.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': mapping(AREA_A),
         'properties': {'SITECODE': 'PTA', 'SITENAME': 'Serra A'}},
        {'type': 'Feature', 'geometry': mapping(AREA_B),
         'properties': {'SITECODE': 'PTB', 'SITENAME': 'Serra B'}}]}))
    monkeypatch.setattr(natura_mod, 'FILE', str(f))
    natura_mod.load.cache_clear()
    yield f
    natura_mod.load.cache_clear()


TEST_URL = os.environ.get('TEST_DATABASE_URL') or 'postgresql://crismap:crismap@localhost:5432/crismap_test'


@pytest.fixture(scope='session', autouse=True)
def _test_datenbank():
    # Eigene Test-Datenbank anlegen
    name = conninfo_to_dict(TEST_URL)['dbname']
    assert name.endswith('_test'), 'Tests nur gegen eine Datenbank mit _test am Ende'
    try:
        with psycopg.connect(make_conninfo(TEST_URL, dbname='postgres'), autocommit=True, connect_timeout=5) as c:
            if not c.execute('SELECT 1 FROM pg_database WHERE datname=%s', (name,)).fetchone():
                c.execute(f'CREATE DATABASE "{name}"')
    except psycopg.OperationalError as e:
        pytest.exit(f'Postgres läuft nicht: docker compose up -d ({e})', returncode=1)


@pytest.fixture(autouse=True)
def tmp_db(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', TEST_URL)
    db.init()
    with db.session() as c:
        c.execute('TRUNCATE events, results')
    return db


@pytest.fixture(autouse=True)
def kein_wetter(monkeypatch):
    # Kein Internet für die Trockenheit
    def fail(*a, **k):
        raise RuntimeError('Tests ohne Internet')
    monkeypatch.setattr(services, 'fire_weather', fail)


def make_event(id='e1', type='fire', lat=39.8, lon=-8.0, severity=5.0, hours=48, **kw):
    now = datetime.now(timezone.utc)
    e = {'id': id, 'type': type, 'lat': lat, 'lon': lon, 'severity': severity,
         'ts': now - timedelta(minutes=5), 'valid_until': now + timedelta(hours=hours),
         'source': 'test', 'props': {}}
    e.update(kw)
    return e


class Resp:
    def __init__(self, data=None, text='', status=200):
        self._data, self.text, self.status = data, text, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status >= 400:
            raise httpx.HTTPStatusError('x', request=None, response=None)
