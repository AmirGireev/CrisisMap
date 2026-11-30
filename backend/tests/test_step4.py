# Tests für Erdbeben, Brände, Unwetter, Sammel-Lauf und /events (ohne Internet).
import httpx
import pytest
from fastapi.testclient import TestClient

from app import db
from app.ingest import firms, run as run_mod, storms, usgs
from app.main import app


class Resp:
    def __init__(self, data=None, text='', status=200):
        self._data, self.text, self.status = data, text, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status >= 400:
            raise httpx.HTTPStatusError('x', request=None, response=None)


def patch_get(monkeypatch, module, resp):
    seen = []

    def fake(url, params=None, timeout=None):
        seen.append((url, params))
        return resp() if callable(resp) else resp
    monkeypatch.setattr(module.httpx, 'get', fake)
    return seen


def quake(id, lon, lat, mag=3.0):
    return {'id': id, 'geometry': {'coordinates': [lon, lat, 10]},
            'properties': {'mag': mag, 'time': 1700000000000, 'place': 'Test'}}


# USGS
def test_usgs_parst_und_filtert(monkeypatch):
    data = {'features': [quake('a', -10.0, 37.0), quake('b', -27.0, 38.0),
                         {'id': 'kaputt'}, quake('c', -9.0, 38.0, mag=None)]}
    seen = patch_get(monkeypatch, usgs, Resp(data))
    out = usgs.fetch()
    assert [e['id'] for e in out] == ['usgs-a', 'usgs-c']
    assert out[0]['type'] == 'earthquake' and out[0]['severity'] == 3.0
    assert out[1]['severity'] == 0
    assert seen[0][1]['minlongitude'] == -13.0


def test_usgs_fehlerstatus(monkeypatch):
    patch_get(monkeypatch, usgs, Resp(status=500))
    with pytest.raises(httpx.HTTPStatusError):
        usgs.fetch()


# FIRMS
CSV = ('latitude,longitude,acq_date,acq_time,frp\n'
       '38.7,-9.1,2026-12-01,1230,12.5\n'
       '40.2,-6.3,2026-12-01,1230,9.0\n'
       '38.7,-27.2,2026-12-01,1230,9.0\n'
       '39.0,-8.0,2026-12-01,1230,abc\n')


def test_firms_nur_portugal(monkeypatch):
    monkeypatch.setenv('FIRMS_MAP_KEY', 'geheim')
    patch_get(monkeypatch, firms, Resp(text=CSV))
    out = firms.fetch()
    assert len(out) == 1
    e = out[0]
    assert e['type'] == 'fire' and e['severity'] == 12.5
    assert e['ts'] == '2026-12-01 1230'


def test_firms_falscher_key(monkeypatch):
    monkeypatch.setenv('FIRMS_MAP_KEY', 'geheim')
    patch_get(monkeypatch, firms, Resp(text='Invalid MAP_KEY'))
    with pytest.raises(RuntimeError):
        firms.fetch()


def test_firms_fehler_ohne_key_in_meldung(monkeypatch):
    monkeypatch.setenv('FIRMS_MAP_KEY', 'geheim')

    def boom(url, timeout=None):
        raise httpx.ConnectError('Fehler bei ' + url)
    monkeypatch.setattr(firms.httpx, 'get', boom)
    with pytest.raises(RuntimeError) as err:
        firms.fetch()
    assert 'geheim' not in str(err.value)
    assert err.value.__cause__ is None


def test_firms_ohne_key(monkeypatch):
    monkeypatch.delenv('FIRMS_MAP_KEY', raising=False)
    with pytest.raises(KeyError):
        firms.fetch()


# Unwetter
def test_grid_nur_land():
    pts = storms.grid()
    assert 30 < len(pts) < 100
    assert all(storms.in_land(lat, lon) for lat, lon in pts)


def test_storms_schwellen(monkeypatch):
    def hourly(gust, rain):
        return {'hourly': {'time': ['t0', 't1'], 'wind_gusts_10m': [10, gust],
                           'precipitation': [0, rain]}}
    n = len(storms.grid())
    items = [hourly(5, 0)] * n
    items[0] = hourly(95, 0)
    items[1] = hourly(20, 15)
    patch_get(monkeypatch, storms, lambda: Resp([items.pop(0) for _ in range(min(40, len(items)))]))
    out = storms.fetch()
    assert len(out) == 2
    assert {e['type'] for e in out} == {'storm'}
    assert out[0]['ts'] == 't1' and out[0]['props']['gust_kmh'] == 95
    assert out[1]['props']['rain_mm_h'] == 15


def test_storms_kaputte_antwort():
    assert storms._event(39.0, -8.0, {}) is None
    assert storms._event(39.0, -8.0, {'hourly': {'time': [], 'wind_gusts_10m': [],
                                                  'precipitation': []}}) is None


# Sammel-Lauf und API
@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 't.db'))
    return db


def ev(id, type):
    return {'id': id, 'type': type, 'lat': 38.0, 'lon': -9.0, 'severity': 2.0, 'ts': 'x'}


def test_run_ein_fehler_stoppt_nicht(tmp_db, monkeypatch, capsys):
    monkeypatch.setattr(usgs, 'fetch', lambda: [ev('q1', 'earthquake')])
    monkeypatch.setattr(firms, 'fetch', lambda: (_ for _ in ()).throw(RuntimeError('kaputt')))
    monkeypatch.setattr(storms, 'fetch', lambda: [ev('s1', 'storm')])
    counts = run_mod.run()
    assert counts == {'usgs': 1, 'firms': None, 'storms': 1}
    assert 'Fehler bei firms' in capsys.readouterr().out


def test_events_endpoint(tmp_db):
    tmp_db.init()
    tmp_db.upsert([ev('q1', 'earthquake'), ev('f1', 'fire')])
    c = TestClient(app)
    alle = c.get('/events').json()
    assert alle['type'] == 'FeatureCollection' and len(alle['features']) == 2
    f = alle['features'][0]
    assert f['geometry'] == {'type': 'Point', 'coordinates': [-9.0, 38.0]}
    assert set(f['properties']) == {'id', 'type', 'severity', 'ts'}
    nur = c.get('/events', params={'type': 'fire'}).json()
    assert [x['properties']['id'] for x in nur['features']] == ['f1']


def test_events_leere_db(tmp_db):
    assert TestClient(app).get('/events').json()['features'] == []


def test_events_sql_text_im_filter(tmp_db):
    r = TestClient(app).get('/events', params={'type': "x' OR '1'='1"})
    assert r.json()['features'] == []
