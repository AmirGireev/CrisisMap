# Tests für Tier-Sichtungen, Zwischenspeicher, Alarm-Regel und /wildlife (ohne Internet).
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from app import db, services
from app.main import app
from app.wildlife import gbif, warm

LAT, LON = 39.8, -8.0


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 't.db'))
    db.init()


def summary(total=0, cats=None, species=None):
    return {'total_sightings': total, 'by_category': cats or {},
            'threatened_species': species or []}


def vulture():
    return summary(60, {'EN': 57}, [{'name': 'Neophron percnopterus', 'sightings': 57,
                                     'category': 'EN'}])


# Alarm-Regel
def test_regel_stufen():
    assert gbif.classify(summary()) == 'low'
    assert gbif.classify(summary(5, {'LC': 5})) == 'watch'
    assert gbif.classify(summary(5, {'VU': 1})) == 'critical'
    assert gbif.classify(summary(5, {'EN': 1})) == 'highly_critical'
    assert gbif.classify(summary(5, {'CR': 1, 'VU': 3})) == 'highly_critical'


def test_gesamtstufe():
    ov = services.overall_level
    assert ov([]) == 'low'
    assert ov([{'level': 'unknown'}]) == 'unknown'
    assert ov([{'level': 'unknown'}, {'level': 'watch'}]) == 'watch'
    assert ov([{'level': 'critical'}, {'level': 'highly_critical'}, {'level': 'low'}]) == 'highly_critical'


# Zusammenrechnen
def test_merge():
    a = summary(10, {'EN': 2, 'LC': 8}, [{'name': 'A a', 'sightings': 2, 'category': 'EN'}])
    b = summary(5, {'EN': 1}, [{'name': 'A a', 'sightings': 1, 'category': 'EN'},
                               {'name': 'B b', 'sightings': 9, 'category': 'VU'}])
    m = gbif.merge([a, b])
    assert m['total_sightings'] == 15 and m['by_category'] == {'EN': 3, 'LC': 8}
    assert [(s['name'], s['sightings']) for s in m['threatened_species']] == [('B b', 9), ('A a', 3)]
    assert gbif.merge([])['total_sightings'] == 0


# Abfrage bei GBIF
def fake_gbif(calls):
    def get(params):
        calls.append(params)
        if 'iucnRedListCategory' in params:
            cat = params['iucnRedListCategory']
            names = {'EN': {'Neophron percnopterus (Linnaeus, 1758)': 57,
                            'Oryctolagus cuniculus (Linnaeus, 1758)': 300},
                     'VU': {'Streptopelia turtur (Linnaeus, 1758)': 7}}.get(cat, {})
            return {'facets': [{'counts': [{'name': n, 'count': c} for n, c in names.items()]}]}
        return {'count': 400, 'facets': [{'counts': [
            {'name': 'LC', 'count': 100}, {'name': 'EN', 'count': 357}, {'name': 'VU', 'count': 7}]}]}
    return get


def test_abfrage_und_ausnahmen(monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, '_get', fake_gbif(calls))
    s = gbif.summarize(-71, 411)
    assert s['total_sightings'] == 400
    names = {(x['name'], x['category']): x['sightings'] for x in s['threatened_species']}
    assert names == {('Neophron percnopterus', 'EN'): 57, ('Streptopelia turtur', 'VU'): 7}
    assert s['by_category'] == {'LC': 100, 'EN': 57, 'VU': 7}
    assert len(calls) == 3


def test_abfrage_parameter(monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, '_get', fake_gbif(calls))
    gbif.summarize(-71, 411)
    p = calls[0]
    assert p['country'] == 'PT' and p['kingdomKey'] == 1 and p['limit'] == 0
    assert p['hasGeospatialIssue'] == 'false' and p['occurrenceStatus'] == 'PRESENT'
    pts = [tuple(map(float, c.split())) for c in p['geometry'][len('POLYGON (('):-2].split(', ')]
    area2 = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:]))
    assert area2 > 0  # gegen den Uhrzeigersinn


def test_ohne_gefaehrdete_nur_eine_abfrage(monkeypatch):
    calls = []

    def get(params):
        calls.append(params)
        return {'count': 3, 'facets': [{'counts': [{'name': 'LC', 'count': 3}]}]}
    monkeypatch.setattr(gbif, '_get', get)
    s = gbif.summarize(0, 0)
    assert len(calls) == 1 and s['threatened_species'] == []


# Zellen
def test_zellen_einer_flaeche():
    cells = gbif.zone_cells(box(-8.05, 39.85, -7.95, 39.95))
    assert set(cells) == {(-81, 398), (-80, 398), (-81, 399), (-80, 399)}
    schmal = gbif.zone_cells(box(-8.0, 39.8, -7.99, 39.81))
    assert len(schmal) == 1


# Zwischenspeicher
def test_zwischenspeicher(monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: calls.append((ix, iy)) or summary(1))
    first = gbif.fetch_cells([(1, 1), (2, 2)])
    assert all(first.values()) and len(calls) == 2
    gbif.fetch_cells([(1, 1), (2, 2)])
    assert len(calls) == 2


def test_zwischenspeicher_laeuft_ab(monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: calls.append(1) or summary(1))
    gbif.fetch_cells([(1, 1)])
    with closing(db.conn()) as c, c:
        c.execute('UPDATE wildlife_cells SET ts=?', (time.time() - 40 * 86400,))
    gbif.fetch_cells([(1, 1)])
    assert len(calls) == 2


def test_obergrenze_und_fehler(monkeypatch):
    def summ(ix, iy):
        if ix == 3:
            raise RuntimeError('kaputt')
        return summary(1)
    monkeypatch.setattr(gbif, 'summarize', summ)
    out = gbif.fetch_cells([(1, 0), (2, 0), (3, 0), (4, 0)], max_fetch=3)
    assert out[(1, 0)] and out[(2, 0)] and out[(3, 0)] is None and out[(4, 0)] is None
    out = gbif.fetch_cells([(1, 0), (2, 0), (3, 0), (4, 0)], max_fetch=3)
    assert out[(4, 0)] and out[(3, 0)] is None


# Bewertung der Zonen
def winds_west():
    return [(20, 270)] * 24


def patch_wind(monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, h: winds_west())


def test_art_nur_in_plus_6h_zone_loest_alarm_aus(monkeypatch):
    patch_wind(monkeypatch)

    def summ(ix, iy):
        return vulture() if (ix == -78 and iy in (397, 398)) else summary(5, {'LC': 5})
    monkeypatch.setattr(gbif, 'summarize', summ)
    res = services.assess([{'lat': LAT, 'lon': LON, 'severity': 5}])
    level = {r['hours']: r['level'] for r in res}
    assert level[0] != 'highly_critical' and level[3] != 'highly_critical'
    assert level[6] == 'highly_critical' and level[12] == 'highly_critical'
    assert services.overall_level(res) == 'highly_critical'
    r6 = next(r for r in res if r['hours'] == 6)
    assert r6['wildlife']['threatened_species'][0]['name'] == 'Neophron percnopterus'
    assert not r6['incomplete']


def test_ohne_daten_ist_unbekannt_nicht_niedrig(monkeypatch):
    patch_wind(monkeypatch)
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: (_ for _ in ()).throw(RuntimeError('x')))
    res = services.assess([{'lat': LAT, 'lon': LON, 'severity': 5}])
    assert {r['level'] for r in res} == {'unknown'}
    assert all(r['incomplete'] for r in res)
    assert services.overall_level(res) == 'unknown'


def test_teilweise_daten_sind_markiert(monkeypatch):
    patch_wind(monkeypatch)
    monkeypatch.setattr(gbif, 'MAX_FETCH', 2)
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: summary(1, {'LC': 1}))
    res = services.assess([{'lat': LAT, 'lon': LON, 'severity': 5}])
    assert any(r['incomplete'] for r in res)
    assert next(r for r in res if r['hours'] == 0)['level'] == 'watch'


def test_geojson_hat_stufe(monkeypatch):
    patch_wind(monkeypatch)
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: summary(1, {'LC': 1}))
    res = services.assess([{'lat': LAT, 'lon': LON, 'severity': 5}])
    props = services.to_geojson(res)['features'][0]['properties']
    assert props['level'] == 'watch' and props['estimate'] is True


# Endpunkt
def test_wildlife_endpunkt(monkeypatch):
    patch_wind(monkeypatch)
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: vulture())
    db.upsert([{'id': 'f1', 'type': 'fire', 'lat': LAT, 'lon': LON, 'severity': 5, 'ts': 'x'}])
    r = TestClient(app).get('/wildlife')
    assert r.status_code == 200
    j = r.json()
    assert j['level'] == 'highly_critical' and j['incomplete'] is False
    assert len(j['zones']) == 4 and len(j['geojson']['features']) == 8
    z = j['zones'][0]
    assert z['species'][0] == {'name': 'Neophron percnopterus', 'category': 'EN', 'sightings': 57 * len(
        gbif.zone_cells(box(-8.01, 39.79, -7.99, 39.81)))} or z['species'][0]['name'] == 'Neophron percnopterus'
    assert len(z['species']) <= 5


def test_wildlife_ohne_braende():
    j = TestClient(app).get('/wildlife').json()
    assert j['level'] == 'low' and j['zones'] == [] and j['geojson']['features'] == []


# Vorwärmen
def test_land_zellen():
    cells = warm.land_cells()
    assert 700 < len(cells) < 1800
    assert (-78, 398) in cells or (-79, 398) in cells
    assert (-300, 380) not in cells


def test_vorwaermen_laeuft_durch(monkeypatch):
    monkeypatch.setattr(warm, 'land_cells', lambda: [(1, 1), (2, 2), (3, 3)])
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: summary(1))
    assert warm.run() == 3
    assert len(gbif._cached([(1, 1), (2, 2), (3, 3)])) == 3
