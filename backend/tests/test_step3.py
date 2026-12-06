# Tests für /health, Gebiet und Datenbank.
import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import db, region
from app.main import app
from tests.conftest import make_event


def test_health():
    r = TestClient(app).get('/health')
    assert r.status_code == 200
    assert r.json() == {'ok': True}


def test_cors_nur_frontend():
    c = TestClient(app)
    ok = c.get('/health', headers={'Origin': 'http://localhost:3000'})
    assert ok.headers.get('access-control-allow-origin') == 'http://localhost:3000'
    fremd = c.get('/health', headers={'Origin': 'http://evil.example'})
    assert 'access-control-allow-origin' not in fremd.headers


def test_bbox_str():
    assert region.bbox_str((1, 2.5, 3, 4)) == '1,2.5,3,4'


@pytest.mark.skipif(not region.has_border_file(),
                    reason='Grenzdatei fehlt')
def test_grenze_spanien_ausgeschlossen():
    assert not region.in_land(40.2, -6.3)


def test_meeresgebiet():
    assert region.in_sea_box(36.0, -10.0)      # Gloria-Verwerfung
    assert region.in_sea_box(38.72, -9.14)     # Lissabon
    assert not region.in_sea_box(38.7, -27.2)  # Azoren
    assert not region.in_sea_box(32.7, -16.9)  # Madeira


def test_mitte_im_gebiet():
    lon, lat = region.CENTER
    assert region.in_sea_box(lat, lon)


def _event(**kw):
    e = make_event('ipma-quake-1', 'earthquake', 37.0, -10.0, 3.1, props={'place': 'Atlantik'})
    e.update(kw)
    return e


def _alle():
    with closing(db.conn()) as c:
        return [dict(r) for r in c.execute('SELECT * FROM events')]


def test_init_zweimal(tmp_db):
    tmp_db.init()


def test_upsert_speichert(tmp_db):
    assert tmp_db.upsert([_event()]) == 1
    rows = _alle()
    assert len(rows) == 1
    assert rows[0]['type'] == 'earthquake'
    assert json.loads(rows[0]['props']) == {'place': 'Atlantik'}


def test_upsert_ueberschreibt_gleiche_id(tmp_db):
    tmp_db.upsert([_event(severity=2.0)])
    tmp_db.upsert([_event(severity=4.0)])
    rows = _alle()
    assert len(rows) == 1 and rows[0]['severity'] == 4.0


def test_upsert_ohne_props(tmp_db):
    e = _event()
    del e['props']
    tmp_db.upsert([e])
    assert json.loads(_alle()[0]['props']) == {}


def test_upsert_unvollstaendig_wird_abgelehnt(tmp_db):
    e = _event()
    del e['lat']
    with pytest.raises(ValueError):
        tmp_db.upsert([e])
    assert _alle() == []
