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


def fake_places(calls):
    def check(zones, now, *a):
        calls.append(zones)
        return {'state': 'ok', 'places': [{'name': 'Serta', 'lon': LON, 'lat': LAT, 'status_now': 'ok', 'level': 'green',
                                           'latest_departure_h': None, 'leave_by': None}]}
    return check


def test_route_rechnet_mit_testbrand(natura, tmp_db, monkeypatch):
    from shapely.geometry import Point
    from app import main
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    seen = {}

    def fake(start, zones):
        seen.update(start=start, zones=zones)
        return {'state': 'ok'}
    monkeypatch.setattr(main.routing, 'escape_route', fake)
    body = {'lat': LAT, 'lon': LON, 'points': [{'lat': LAT, 'lon': LON}]}
    r = TestClient(app).post('/escape/test', json=body)
    assert r.json() == {'state': 'ok'} and seen['start'] == (LON, LAT)
    assert seen['zones'][max(seen['zones'])].contains(Point(LON, LAT))
    assert tmp_db.list_events('fire') == []


def test_route_testbrand_ungueltig(tmp_db):
    c = TestClient(app)
    assert c.post('/escape/test', json={'lat': LAT, 'lon': LON, 'points': []}).status_code == 422
    assert c.post('/escape/test', json={'lat': LAT, 'lon': LON, 'points': [{'lat': 40.4, 'lon': -3.7}]}).status_code == 422
    sea = c.post('/escape/test', json={'lat': 40.4, 'lon': -3.7, 'points': [{'lat': LAT, 'lon': LON}]})
    assert sea.json() == {'state': 'outside'}


def test_dorf_warnungen_mit_testbrand_und_zwischenspeicher(natura, tmp_db, monkeypatch):
    from app import testfires
    from app.routing import places
    testfires._cache.clear()
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    calls = []
    monkeypatch.setattr(places, 'check_places', fake_places(calls))
    c = TestClient(app)
    body = {'points': [{'lat': LAT, 'lon': LON}]}
    r = c.post('/warnings/test', json=body).json()
    assert r['state'] == 'ok' and r['places'][0]['name'] == 'Serta'
    c.post('/warnings/test', json=body)
    assert len(calls) == 1
    c.post('/warnings/test', json={'points': [{'lat': LAT + 0.5, 'lon': LON}]})
    assert len(calls) == 2
    assert c.post('/warnings/test', json={'points': [{'lat': 40.4, 'lon': -3.7}]}).status_code == 422


def test_wind_regler_mit_testbrand(natura, tmp_db, monkeypatch):
    from app import testfires
    from app.routing import places
    testfires._cache.clear()
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    monkeypatch.setattr(places, 'check_places', fake_places([]))
    c = TestClient(app)
    plain = {'speed_factor': 1.5, 'turn_deg': 0, 'quick': True}
    assert c.post('/simulate', json=plain).json() == {'state': 'no_fire'}
    j = c.post('/simulate', json={**plain, 'points': [{'lat': LAT, 'lon': LON}]}).json()
    assert j['state'] == 'ok' and j['after']['zones']['features'] and j['after']['warnings']['state'] == 'computing'
    full = c.post('/simulate', json={**plain, 'quick': False, 'points': [{'lat': LAT, 'lon': LON}]}).json()
    assert full['state'] == 'ok' and full['before']['warnings']['state'] == 'ok'
    assert c.post('/simulate', json={**plain, 'points': [{'lat': LAT, 'lon': LON}] * 6}).status_code == 422
