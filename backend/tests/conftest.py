# Gemeinsame Test-Hilfen: Wegwerf-Datenbank, eine kleine Natura-2000-Testdatei und eine falsche Web-Antwort.
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from shapely.geometry import box, mapping

from app import db
from app.protected import natura as natura_mod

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


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 't.db'))
    db.init()
    return db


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


@pytest.fixture(autouse=True)
def _kein_postgres(monkeypatch):
    # Tests laufen nie gegen die echte Datenbank
    monkeypatch.delenv('DATABASE_URL', raising=False)
