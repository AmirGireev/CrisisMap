# Tests für das Backend-Grundgerüst: /health-Endpunkt, Gebiets-Funktionen (region.py)
# und die Ereignis-Datenbank (db.py). Die Datenbank läuft dabei in einer Wegwerf-Datei.
import json

import pytest
from fastapi.testclient import TestClient

from app import db, region
from app.main import app


# ---------- main.py ----------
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


# ---------- region.py ----------
def test_bbox_str():
    assert region.bbox_str((1, 2.5, 3, 4)) == '1,2.5,3,4'


def test_land_punkte():
    assert region.in_land(38.72, -9.14)        # Lissabon
    assert region.in_land(41.15, -8.61)        # Porto
    assert not region.in_land(38.7, -27.2)     # Azoren
    assert not region.in_land(40.4, -3.7)      # Madrid
    assert not region.in_land(39.0, -11.0)     # offener Atlantik


@pytest.mark.skipif(not region.has_border_file(),
                    reason='portugal_mainland.geojson fehlt (nur Rechteck-Notlösung)')
def test_grenze_spanien_ausgeschlossen():
    # Nur mit echter Landesgrenze: Punkt in Spanien, aber noch im Rechteck
    assert not region.in_land(40.2, -6.3)


def test_meeresgebiet():
    assert region.in_sea_box(36.0, -10.0)      # Gloria-Verwerfung
    assert region.in_sea_box(38.72, -9.14)     # Lissabon
    assert not region.in_sea_box(38.7, -27.2)  # Azoren
    assert not region.in_sea_box(32.7, -16.9)  # Madeira


def test_mitte_im_gebiet():
    lon, lat = region.CENTER
    assert region.in_sea_box(lat, lon)


# ---------- db.py ----------
@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 'test.db'))
    db.init()
    return db


def _event(**kw):
    e = {'id': 'usgs-1', 'type': 'earthquake', 'lat': 37.0, 'lon': -10.0,
         'severity': 3.1, 'ts': '123', 'props': {'place': 'Atlantik'}}
    e.update(kw)
    return e


def _alle():
    from contextlib import closing
    with closing(db.conn()) as c:
        return [dict(r) for r in c.execute('SELECT * FROM events')]


def test_init_zweimal(tmp_db):
    tmp_db.init()  # darf nicht abstürzen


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


def test_upsert_sql_text_ist_nur_text(tmp_db):
    # Fremde Texte werden nie als Befehl ausgeführt
    tmp_db.upsert([_event(id="x'); DROP TABLE events;--")])
    assert len(_alle()) == 1
