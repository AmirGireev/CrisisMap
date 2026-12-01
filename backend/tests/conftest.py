# Gemeinsame Test-Hilfen: Wegwerf-Datenbank und eine kleine Natura-2000-Testdatei.
import json

import pytest
from shapely.geometry import box, mapping

from app import db
from app.protected import natura as natura_mod

# Zwei Testgebiete: A liegt bei Sertã, B im Nordosten
AREA_A = box(-8.05, 39.75, -7.85, 39.95)
AREA_B = box(-6.9, 41.0, -6.7, 41.2)


def clear_caches():
    natura_mod.load.cache_clear()


@pytest.fixture
def natura(tmp_path, monkeypatch):
    f = tmp_path / 'natura.geojson'
    f.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': mapping(AREA_A),
         'properties': {'SITECODE': 'PTA', 'SITENAME': 'Serra A'}},
        {'type': 'Feature', 'geometry': mapping(AREA_B),
         'properties': {'SITECODE': 'PTB', 'SITENAME': 'Serra B'}}]}))
    monkeypatch.setattr(natura_mod, 'FILE', str(f))
    clear_caches()
    yield f
    clear_caches()


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 't.db'))
    db.init()
    return db


def make_event(id='e1', type='fire', lat=39.8, lon=-8.0, severity=5.0, hours=48, **kw):
    # Gültiges Beispiel-Ereignis, das jetzt beginnt und in `hours` Stunden abläuft
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    e = {'id': id, 'type': type, 'lat': lat, 'lon': lon, 'severity': severity,
         'ts': now - timedelta(minutes=5), 'valid_until': now + timedelta(hours=hours),
         'source': 'test', 'props': {}}
    e.update(kw)
    return e
