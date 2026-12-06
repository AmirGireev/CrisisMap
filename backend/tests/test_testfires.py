# Tests für den Endpunkt, der eigene Test-Brände in Prognose und Schutzgebiets-Alarm einrechnet (ohne Internet).
from fastapi.testclient import TestClient

from app import services
from app.main import app
from tests.conftest import make_event

LAT, LON = 39.8, -8.0


def winds():
    return [(20, 270)] * 24


def post(points):
    return TestClient(app).post('/forecast/test', json={'points': points})


def test_testbrand_gibt_zonen_und_alarm(natura, tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    r = post([{'lat': LAT, 'lon': LON}])
    assert r.status_code == 200
    j = r.json()
    assert {f['properties']['hours'] for f in j['zones']['features']} == {0, 3, 6, 12}
    assert j['alerts'] and j['alerts'][0]['area_code'] == 'PTA' and j['alerts'][0]['estimate'] is True


def test_echte_brandherde_bleiben_dabei(natura, tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    tmp_db.upsert([make_event('f', 'fire', 38.0, -8.5, 5)])
    clusters = {f['properties']['cluster'] for f in post([{'lat': LAT, 'lon': LON}]).json()['zones']['features']}
    assert len(clusters) == 2


def test_testbrand_wird_nicht_gespeichert(natura, tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    post([{'lat': LAT, 'lon': LON}])
    assert tmp_db.list_events('fire') == []
    assert TestClient(app).get('/forecast').json()['features'] == []


def test_ungueltige_testbraende(tmp_db):
    assert post([]).status_code == 422
    assert post([{'lat': LAT, 'lon': LON}] * 6).status_code == 422
    assert post([{'lat': 95, 'lon': LON}]).status_code == 422
    assert post([{'lat': LAT, 'lon': LON, 'x': 1}]).status_code == 422
    assert post([{'lat': 40.4, 'lon': -3.7}]).status_code == 422
    assert post([{'lat': 32.7, 'lon': -16.9}]).status_code == 422
