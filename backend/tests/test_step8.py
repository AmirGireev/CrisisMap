# Tests für die Was-wäre-wenn-Simulation (Eingaben, Wind, Zwischenspeicher, schneller Teil), ohne Internet.
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from app import db, services, simulation
from app.main import app
from app.routing import places, precompute
from tests.conftest import make_event

LAT, LON = 39.85, -7.6


@pytest.fixture(autouse=True)
def sauber(monkeypatch):
    simulation._cache.clear()
    monkeypatch.setattr(precompute, 'warnings', lambda: (db.load_result('warnings') or (0, {'state': 'computing', 'places': []}))[1])
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: [(20, 270)] * 24)
    monkeypatch.setattr(places, 'check_places', lambda zones, now=None, max_places=None: {
        'state': 'ok', 'places': [{'name': 'Dorf', 'lon': -7.9, 'lat': 39.85, 'status_now': 'ok',
                                   'level': 'red' if zones[12].intersects(box(-7.95, 39.8, -7.85, 39.9)) else 'green',
                                   'latest_departure_h': 0, 'leave_by': None}]})


@pytest.mark.parametrize('body', [
    {'speed_factor': 0.4, 'turn_deg': 0}, {'speed_factor': 3.1, 'turn_deg': 0},
    {'speed_factor': 1, 'turn_deg': 181}, {'speed_factor': 1, 'turn_deg': -181},
    {'speed_factor': 'schnell', 'turn_deg': 0}, {'speed_factor': 1}, {},
    {'speed_factor': 1, 'turn_deg': 0, 'extra': 1}, {'speed_factor': 'NaN', 'turn_deg': 0}])
def test_simulate_prueft_eingaben(tmp_db, body):
    assert TestClient(app).post('/simulate', json=body).status_code == 422


def test_simulate_ohne_feuer(tmp_db):
    r = TestClient(app).post('/simulate', json={'speed_factor': 2, 'turn_deg': 90})
    assert r.json() == {'state': 'no_fire'}


def test_simulate_ohne_winddaten(tmp_db, monkeypatch):
    def kaputt(*a):
        raise RuntimeError('weg')
    monkeypatch.setattr(services, 'wind_forecast', kaputt)
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    assert TestClient(app).post('/simulate', json={'speed_factor': 2, 'turn_deg': 90}).json() == {
        'state': 'unavailable'}


def mitte(geo, hours, band='possible'):
    f = [x for x in geo['features'] if x['properties']['hours'] == hours and x['properties']['band'] == band][0]
    ring = f['geometry']['coordinates'][0]
    return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)


def test_wind_drehen_verschiebt_zonen_alarme_und_orte(tmp_db, natura):
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    precompute.run()
    r = TestClient(app).post('/simulate', json={'speed_factor': 1, 'turn_deg': 180}).json()
    assert r['state'] == 'ok' and r['params'] == {'speed_factor': 1.0, 'turn_deg': 180.0}
    vx, vy = mitte(r['before']['zones'], 12)
    nx, ny = mitte(r['after']['zones'], 12)
    assert vx > LON and nx < LON
    assert r['before']['alerts'] == [] and [a['area_code'] for a in r['after']['alerts']] == ['PTA']
    assert r['before']['warnings']['places'][0]['level'] == 'green'
    assert r['after']['warnings']['places'][0]['level'] == 'red'


def test_simulate_neunzig_grad_wandert_nach_sueden(tmp_db, natura):
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    r = TestClient(app).post('/simulate', json={'speed_factor': 1, 'turn_deg': 90}).json()
    vx, vy = mitte(r['before']['zones'], 12)
    nx, ny = mitte(r['after']['zones'], 12)
    assert ny < vy - 0.05


def test_schnellerer_wind_macht_zonen_groesser(tmp_db, natura):
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    r = TestClient(app).post('/simulate', json={'speed_factor': 2, 'turn_deg': 0}).json()
    flaeche = lambda geo: sum(box(*_bounds(f)).area for f in geo['features']
                              if f['properties']['hours'] == 12 and f['properties']['band'] == 'possible')
    assert flaeche(r['after']['zones']) > 1.5 * flaeche(r['before']['zones'])


def _bounds(f):
    xs = [p[0] for p in f['geometry']['coordinates'][0]]
    ys = [p[1] for p in f['geometry']['coordinates'][0]]
    return min(xs), min(ys), max(xs), max(ys)


def test_regler_werte_werden_gerastert():
    class Req:
        speed_factor, turn_deg = 1.2345, 92.4
    assert simulation.snap(Req) == (1.2, 90.0)


def test_gleiche_simulation_wird_nicht_zweimal_gerechnet(tmp_db, natura, monkeypatch):
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    c = TestClient(app)
    a = c.post('/simulate', json={'speed_factor': 2, 'turn_deg': 90}).json()
    monkeypatch.setattr(services, 'build_forecast', lambda *x, **k: pytest.fail('neu gerechnet'))
    assert c.post('/simulate', json={'speed_factor': 2.02, 'turn_deg': 91}).json() == a


def test_simulate_fehler_gibt_meldung(tmp_db, monkeypatch):
    def kaputt(*a):
        raise MemoryError('x')
    monkeypatch.setattr(simulation, 'simulate', kaputt)
    r = TestClient(app).post('/simulate', json={'speed_factor': 2, 'turn_deg': 90})
    assert r.status_code == 200 and r.json() == {'state': 'unavailable'}


def test_schneller_teil_hat_zonen_aber_noch_keine_orte(tmp_db, natura, monkeypatch):
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    monkeypatch.setattr(places, 'check_places', lambda *a, **k: pytest.fail('Orte gerechnet'))
    r = TestClient(app).post('/simulate', json={'speed_factor': 1, 'turn_deg': 180, 'quick': True}).json()
    assert r['state'] == 'ok'
    assert r['after']['warnings'] == {'state': 'computing', 'places': []}
    assert [a['area_code'] for a in r['after']['alerts']] == ['PTA']
    assert mitte(r['after']['zones'], 12)[0] < LON


def test_schneller_teil_ohne_feuer_und_ohne_wind(tmp_db, monkeypatch):
    c = TestClient(app)
    body = {'speed_factor': 2, 'turn_deg': 90, 'quick': True}
    assert c.post('/simulate', json=body).json() == {'state': 'no_fire'}
    monkeypatch.setattr(services, 'wind_forecast', lambda *a: (_ for _ in ()).throw(RuntimeError('weg')))
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    assert c.post('/simulate', json=body).json() == {'state': 'unavailable'}


def test_volle_simulation_prueft_nur_die_naechsten_orte(tmp_db, natura, monkeypatch):
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    gesehen = []
    monkeypatch.setattr(places, 'check_places', lambda zones, now=None, max_places=None: gesehen.append(max_places) or {
        'state': 'ok', 'places': []})
    TestClient(app).post('/simulate', json={'speed_factor': 1.5, 'turn_deg': 45})
    assert simulation.SIM_PLACES in gesehen
