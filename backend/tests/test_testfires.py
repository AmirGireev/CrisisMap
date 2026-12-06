# Tests für den Endpunkt, der eigene Test-Brände in Prognose und Schutzgebiets-Alarm einrechnet (ohne Internet).
import json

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


def extra(*pts):
    from types import SimpleNamespace
    from app import testfires
    return testfires.extra_points([SimpleNamespace(lat=a, lon=b) for a, b in pts])


def test_assistent_kennt_testbrand_und_sagt_es(natura, tmp_db, monkeypatch):
    from app.report import summary
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    f = summary.build_facts('fires', extra=extra((LAT, LON)))
    assert f['test_fires']['count'] == 1
    w = f['wildfires']
    assert w['showing'] == 'now' and w['fires_burning_now'] == 1
    assert 'is_test_fire' not in json.dumps(summary.build_facts('fires'))
    assert 'test_fires' not in summary.build_facts('fires')


def test_assistent_echter_und_testbrand_getrennt(natura, tmp_db, monkeypatch):
    from app.report import summary
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    tmp_db.upsert([make_event('f', 'fire', 38.0, -8.5, 5)])
    w = summary.build_facts('fires', extra=extra((LAT, LON)))['wildfires']
    assert w['fires_burning_now'] == 2


def test_assistent_schutzgebiet_und_dorf_mit_testbrand(natura, tmp_db, monkeypatch):
    from app import testfires
    from app.report import summary
    from app.routing import places
    testfires._cache.clear()
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    monkeypatch.setattr(places, 'check_places', fake_places([]))
    ex = extra((LAT, LON))
    w = summary.build_facts('fires', extra=ex)['wildfires']
    assert w['protected_areas_that_may_be_reached'] >= 1 and w['villages_check'] == 'ok'


def test_assistent_ort_nahe_testbrand(natura, tmp_db, monkeypatch):
    from app import testfires
    from app.report import summary
    from app.routing import places
    testfires._cache.clear()
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    monkeypatch.setattr(places, 'check_places', fake_places([]))
    s = summary.build_facts('spot', (LAT, LON), extra((LAT, LON)))['selected_spot']
    nf = s['wildfires']['nearest_fire']
    assert nf['is_test_fire'] is True and nf['km'] < 1 and s['wildfires']['showing'] == 'now'


def test_assistent_antwort_enthaelt_testbrand_hinweis(natura, tmp_db, monkeypatch):
    from app.report import gemini, summary
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    seen = {}

    def gen(system, contents):
        seen.update(system=system, contents=contents)
        return 'One simulated test fire is burning.'
    monkeypatch.setattr(summary, '_generate', gen)
    summary._cache.clear()
    r = TestClient(app).post('/summary', json={'topic': 'fires', 'points': [{'lat': LAT, 'lon': LON}]}).json()
    assert r['source'] == 'ai' and 'test fire' in r['text']
    assert '"test_fires"' in seen['contents'] and 'simulated test fire' in seen['system']
    assert r['focus']
    assert TestClient(app).post('/summary', json={'topic': 'fires', 'points': [{'lat': LAT, 'lon': LON}] * 6}).status_code == 422


def test_assistent_testbrand_als_ereignis(natura, tmp_db, monkeypatch):
    from app import testfires
    from app.report import summary
    from app.routing import places
    testfires._cache.clear()
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    monkeypatch.setattr(places, 'check_places', fake_places([]))
    ex = extra((LAT, LON))
    f = summary.build_facts('fires', extra=ex, event=summary._test_event(ex, 0))
    e = f['selected_event']
    assert e['is_test_fire'] is True and e['still_active'] is True
    assert 'detected_hours_ago' not in e and 'first_detected_hours_ago' not in e
    assert 'wildfires' not in f and e['protected_areas_total'] >= 1
    assert summary._test_event(ex, 3) is None


def test_assistent_testbrand_ereignis_anfrage(natura, tmp_db, monkeypatch):
    from app.report import summary
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    monkeypatch.setattr(summary, '_generate', lambda s, c: 'One simulated test fire is burning.')
    summary._cache.clear()
    pts = [{'lat': LAT, 'lon': LON}]
    c = TestClient(app)
    assert c.post('/summary', json={'topic': 'fires', 'points': pts, 'test_index': 0}).json()['source'] == 'ai'
    assert c.post('/summary', json={'topic': 'fires', 'points': pts, 'test_index': 1}).status_code == 422
    assert c.post('/summary', json={'topic': 'fires', 'test_index': 0}).status_code == 422
    assert c.post('/summary', json={'topic': 'fires', 'points': pts, 'test_index': 0, 'event_id': 'x'}).status_code == 422
    assert c.post('/summary', json={'topic': 'fires', 'points': pts, 'test_index': 0, 'lat': 39, 'lon': -8}).status_code == 422
