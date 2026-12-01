# Tests für GBIF-Abfrage, Zwischenspeicher und die automatische Gefahr für Schutzgebiete (ohne Internet).
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import db
from app import services
from app.main import app
from app.wildlife import gbif, habitat, refuge, warm
from tests.conftest import AREA_A

LAT, LON = 39.8, -8.0
CELL_IN_A = (-80, 398)  # -8.0 bis -7.9 Grad, 39.8 bis 39.9 Grad, liegt in Gebiet A


def summary(species=None, total=10):
    sp = species or []
    return {'total_sightings': total,
            'by_category': {c: sum(x['sightings'] for x in sp if x['category'] == c)
                            for c in ('CR', 'EN')},
            'threatened_species': sp}


def desman(n=12):
    return summary([{'name': 'Galemys pyrenaicus', 'sightings': n, 'category': 'EN'}])


# Abfrage bei GBIF
def fake_gbif(calls):
    def get(params):
        calls.append(params)
        if 'iucnRedListCategory' in params:
            cat = params['iucnRedListCategory']
            names = {'EN': {'Galemys pyrenaicus (Geoffroy, 1811)': 12,
                            'Oryctolagus cuniculus (Linnaeus, 1758)': 300,
                            'Mauremys sinensis (Gray, 1834)': 9},
                     'CR': {}}.get(cat, {})
            return {'facets': [{'counts': [{'name': n, 'count': c} for n, c in names.items()]}]}
        return {'count': 400, 'facets': [{'counts': [
            {'name': 'LC', 'count': 100}, {'name': 'EN', 'count': 321}]}]}
    return get


def test_abfrage_nur_gefaehrdete_und_ohne_ausnahmen(monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, '_get', fake_gbif(calls))
    s = gbif.summarize(-80, 398)
    assert [(x['name'], x['sightings'], x['category']) for x in s['threatened_species']] == [
        ('Galemys pyrenaicus', 12, 'EN')]
    assert s['by_category']['EN'] == 12
    assert len(calls) == 2  # erst die Stufen, dann nur die Arten der Stufe EN


def test_abfrage_parameter(monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, '_get', fake_gbif(calls))
    gbif.summarize(-80, 398)
    p = calls[0]
    assert p['country'] == 'PT' and p['kingdomKey'] == 1 and p['limit'] == 0
    assert p['classKey'] == [359, 358, 11592253, 11418114]
    assert p['hasGeospatialIssue'] == 'false' and p['occurrenceStatus'] == 'PRESENT'
    pts = [tuple(map(float, c.split())) for c in p['geometry'][len('POLYGON (('):-2].split(', ')]
    assert sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:])) > 0  # gegen den Uhrzeigersinn
    assert {c.get('iucnRedListCategory') for c in calls[1:]} <= {'CR', 'EN'}


def test_ohne_gefaehrdete_nur_eine_abfrage(monkeypatch):
    calls = []

    def get(params):
        calls.append(params)
        return {'count': 3, 'facets': [{'counts': [{'name': 'LC', 'count': 3}]}]}
    monkeypatch.setattr(gbif, '_get', get)
    s = gbif.summarize(0, 0)
    assert len(calls) == 1 and s['threatened_species'] == []


def test_mindestens_fuenf_sichtungen():
    s = summary([{'name': 'A a', 'sightings': 4, 'category': 'EN'},
                 {'name': 'B b', 'sightings': 5, 'category': 'CR'}])
    assert [x['name'] for x in gbif.qualifying(s)] == ['B b']


def test_ausnahmen_enthalten_wale_kaninchen_haustiere():
    for name in ('Oryctolagus cuniculus', 'Balaenoptera musculus', 'Mauremys sinensis'):
        assert name in gbif.IGNORED
    assert 'Galemys pyrenaicus' not in gbif.IGNORED


def test_merge():
    a = summary([{'name': 'A a', 'sightings': 2, 'category': 'EN'}])
    b = summary([{'name': 'A a', 'sightings': 1, 'category': 'EN'},
                 {'name': 'B b', 'sightings': 9, 'category': 'CR'}])
    m = gbif.merge([a, b])
    assert [(s['name'], s['sightings']) for s in m['threatened_species']] == [('B b', 9), ('A a', 3)]


# Zellen und Zwischenspeicher
def test_zellen_einer_flaeche():
    from shapely.geometry import box
    cells = gbif.zone_cells(box(-8.05, 39.85, -7.95, 39.95))
    assert set(cells) == {(-81, 398), (-80, 398), (-81, 399), (-80, 399)}


def test_zwischenspeicher(tmp_db, monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: calls.append((ix, iy)) or summary())
    first = gbif.fetch_cells([(1, 1), (2, 2)])
    assert all(first.values()) and len(calls) == 2
    gbif.fetch_cells([(1, 1), (2, 2)])
    assert len(calls) == 2


def test_zwischenspeicher_laeuft_ab(tmp_db, monkeypatch):
    calls = []
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: calls.append(1) or summary())
    gbif.fetch_cells([(1, 1)])
    with closing(db.conn()) as c, c:
        c.execute('UPDATE wildlife_v2 SET ts=?', (time.time() - 40 * 86400,))
    gbif.fetch_cells([(1, 1)])
    assert len(calls) == 2


def test_obergrenze_und_fehler(tmp_db, monkeypatch):
    def summ(ix, iy):
        if ix == 3:
            raise RuntimeError('kaputt')
        return summary()
    monkeypatch.setattr(gbif, 'summarize', summ)
    out = gbif.fetch_cells([(1, 0), (2, 0), (3, 0), (4, 0)], max_fetch=3)
    assert out[(1, 0)] and out[(2, 0)] and out[(3, 0)] is None and out[(4, 0)] is None
    out = gbif.fetch_cells([(1, 0), (2, 0), (3, 0), (4, 0)], max_fetch=3)
    assert out[(4, 0)] and out[(3, 0)] is None


# Automatische Gefahr für Schutzgebiete
def patch_wind(monkeypatch, direction=270):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, h: [(20, direction)] * 24)


def fill_all_cells(monkeypatch, per_cell):
    # Alle Quadrate an Schutzgebieten gelten als geladen
    for c in habitat.target_cells():
        gbif._store(c, per_cell.get(c, summary()))


def fire(lat=LAT, lon=LON):
    return [{'lat': lat, 'lon': lon, 'severity': 5}]


def test_feuer_im_schutzgebiet_ohne_seltene_arten_ist_kritisch(natura, tmp_db, monkeypatch):
    patch_wind(monkeypatch)
    fill_all_cells(monkeypatch, {})
    res = services.assess(fire())
    assert {r['level'] for r in res} == {'critical'}
    assert res[0]['areas'] == ['Serra A'] and res[0]['species'] == []
    assert not any(r['incomplete'] for r in res)


def test_feuer_im_lebensraum_ist_hohe_gefahr(natura, tmp_db, monkeypatch):
    patch_wind(monkeypatch)
    fill_all_cells(monkeypatch, {CELL_IN_A: desman()})
    res = services.assess(fire())
    assert {r['level'] for r in res} == {'highly_critical'}
    assert res[0]['species'][0] == {'name': 'Galemys pyrenaicus', 'category': 'EN', 'sightings': 12}
    assert services.overall_level(res) == 'highly_critical'


def test_zu_wenige_sichtungen_zaehlen_nicht(natura, tmp_db, monkeypatch):
    patch_wind(monkeypatch)
    fill_all_cells(monkeypatch, {CELL_IN_A: desman(4)})
    res = services.assess(fire())
    assert {r['level'] for r in res} == {'critical'}


def test_feuer_ausserhalb_ist_niedrig(natura, tmp_db, monkeypatch):
    patch_wind(monkeypatch, direction=90)  # Wind aus Osten, Feuer zieht nach Westen, weg vom Gebiet
    fill_all_cells(monkeypatch, {CELL_IN_A: desman()})
    res = services.assess(fire(39.8, -8.5))
    assert {r['level'] for r in res} == {'low'}
    assert services.overall_level(res) == 'low'


def test_feuer_breitet_sich_aufs_schutzgebiet_aus(natura, tmp_db, monkeypatch):
    # Feuer westlich von Gebiet A, Wind aus Westen: erst später erreicht die Zone den Lebensraum
    patch_wind(monkeypatch)
    fill_all_cells(monkeypatch, {CELL_IN_A: desman()})
    res = services.assess(fire(39.8, -8.12))
    level = {r['hours']: r['level'] for r in res}
    assert level[0] == 'low'
    assert level[12] == 'highly_critical'
    order = ['low', 'critical', 'highly_critical']
    assert [order.index(level[h]) for h in (0, 3, 6, 12)] == sorted(order.index(level[h]) for h in (0, 3, 6, 12))
    assert services.overall_level(res) == 'highly_critical'


def test_fehlende_daten_sind_markiert(natura, tmp_db, monkeypatch):
    patch_wind(monkeypatch)
    cells = habitat.target_cells()
    for c in cells:
        if c != CELL_IN_A:
            gbif._store(c, summary())
    res = services.assess(fire())
    assert all(r['incomplete'] for r in res)
    assert {r['level'] for r in res} == {'critical'}


def test_ohne_natura_datei_unbekannt(tmp_path, tmp_db, monkeypatch):
    from tests.conftest import clear_caches
    monkeypatch.setattr(refuge, 'FILE', str(tmp_path / 'fehlt.geojson'))
    clear_caches()
    patch_wind(monkeypatch)
    res = services.assess(fire())
    assert {r['level'] for r in res} == {'unknown'}
    assert services.overall_level(res) == 'unknown'


def test_gesamtstufe():
    ov = services.overall_level
    assert ov([]) == 'low'
    assert ov([{'level': 'unknown'}]) == 'unknown'
    assert ov([{'level': 'unknown'}, {'level': 'critical'}]) == 'critical'
    assert ov([{'level': 'critical'}, {'level': 'highly_critical'}, {'level': 'low'}]) == 'highly_critical'


def test_geojson_hat_stufe(natura, tmp_db, monkeypatch):
    patch_wind(monkeypatch)
    fill_all_cells(monkeypatch, {})
    props = services.to_geojson(services.assess(fire()))['features'][0]['properties']
    assert props['level'] == 'critical' and props['estimate'] is True


# Endpunkte
def test_wildlife_endpunkt(natura, tmp_db, monkeypatch):
    patch_wind(monkeypatch)
    monkeypatch.setattr(habitat, 'ensure_filling', lambda: False)
    fill_all_cells(monkeypatch, {CELL_IN_A: desman()})
    from tests.conftest import make_event
    db.upsert([make_event('f1', 'fire', LAT, LON, 5)])
    j = TestClient(app).get('/wildlife').json()
    assert j['available'] is True and j['level'] == 'highly_critical' and j['incomplete'] is False
    assert len(j['zones']) == 4 and len(j['geojson']['features']) == 8
    z = j['zones'][0]
    assert z['areas'] == ['Serra A'] and z['species'][0]['name'] == 'Galemys pyrenaicus'


def test_wildlife_ohne_braende(natura, tmp_db, monkeypatch):
    monkeypatch.setattr(habitat, 'ensure_filling', lambda: False)
    j = TestClient(app).get('/wildlife').json()
    assert j['level'] == 'low' and j['zones'] == [] and j['geojson']['features'] == []


def test_wildlife_startet_nachladen(natura, tmp_db, monkeypatch):
    started = []
    monkeypatch.setattr(habitat, 'ensure_filling', lambda: started.append(1) or False)
    TestClient(app).get('/wildlife')
    assert started == [1]


def test_geschuetzte_gebiete_endpunkt(natura, tmp_db):
    j = TestClient(app).get('/protected').json()
    assert j['available'] is True and len(j['geojson']['features']) == 2


def test_geschuetzte_gebiete_ohne_datei(tmp_path, tmp_db, monkeypatch):
    from tests.conftest import clear_caches
    monkeypatch.setattr(refuge, 'FILE', str(tmp_path / 'fehlt.geojson'))
    clear_caches()
    j = TestClient(app).get('/protected').json()
    assert j == {'available': False, 'geojson': {'type': 'FeatureCollection', 'features': []}}


# Vorwärmen
def test_zielquadrate_nur_an_schutzgebieten(natura):
    cells = set(habitat.target_cells())
    assert CELL_IN_A in cells
    assert (-81, 398) in cells and (-69, 410) in cells
    assert (0, 0) not in cells and len(cells) < 40


def test_vorwaermen_laeuft_durch(natura, tmp_db, monkeypatch):
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: summary())
    n = len(habitat.target_cells())
    assert warm.run() == n
    assert len(gbif.cached_many(habitat.target_cells())) == n


def test_vorwaermen_ohne_datei(tmp_path, tmp_db, monkeypatch):
    from tests.conftest import clear_caches
    monkeypatch.setattr(refuge, 'FILE', str(tmp_path / 'fehlt.geojson'))
    clear_caches()
    assert warm.run() == 0
