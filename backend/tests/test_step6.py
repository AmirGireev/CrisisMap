# Tests für Natura-2000-Datei, Schutzgebiets-Ebene und automatischen Alarm (kleine Beispieldatei, kein Internet).
import json

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box, mapping

from app import services
from app.main import app
from app.protected import natura as nat, prepare_natura
from tests.conftest import AREA_A, make_event

LAT, LON = 39.8, -8.0


def winds(speed=20, d=270):
    return [(speed, d)] * 24


def zone(cluster, hours, geom):
    return {'cluster': cluster, 'hours': hours, 'poly': geom, 'core': geom}


# Alarm-Regel
def test_ohne_datei_kein_alarm(tmp_path, monkeypatch):
    monkeypatch.setattr(nat, 'FILE', str(tmp_path / 'fehlt.geojson'))
    assert not nat.has_file()
    assert nat.alerts([zone('c1', 0, AREA_A)]) == []


def test_beruehrung_gibt_alarm(natura):
    out = nat.alerts([zone('c1', 6, box(-8.1, 39.7, -8.0, 39.8))])
    assert out == [{'cluster': 'c1', 'area_code': 'PTA', 'area_name': 'Serra A', 'hours': 6,
                    'estimate': True}]


def test_ohne_beruehrung_kein_alarm(natura):
    assert nat.alerts([zone('c1', 12, box(-9.5, 38.0, -9.4, 38.1))]) == []


def test_fruehester_zeitpunkt_pro_herd_und_gebiet(natura):
    nah, weit = box(-8.1, 39.7, -8.0, 39.8), box(-8.5, 39.5, -7.9, 40.0)
    out = nat.alerts([zone('c1', 12, weit), zone('c1', 3, weit), zone('c1', 6, nah),
                         zone('c2', 12, nah)])
    assert [(a['cluster'], a['hours']) for a in out] == [('c1', 3), ('c2', 12)]


def test_mehrere_gebiete_sortiert(natura):
    gross = box(-9, 39, -6, 42)
    out = nat.alerts([zone('c1', 3, gross)])
    assert [a['area_name'] for a in out] == ['Serra A', 'Serra B']


def test_kaputte_eintraege_werden_uebersprungen(tmp_path, monkeypatch):
    f = tmp_path / 'n.geojson'
    f.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': mapping(AREA_A),
         'properties': {'SITECODE': 'PT1', 'SITENAME': 'Serra', 'SITETYPE': 'B'}},
        {'type': 'Feature', 'geometry': mapping(AREA_A), 'properties': {}},
        {'type': 'Feature', 'geometry': mapping(AREA_A), 'properties': {'SITECODE': 'ES1'}},
        {'type': 'Feature', 'geometry': None, 'properties': {'SITECODE': 'PT2'}}]}))
    monkeypatch.setattr(nat, 'FILE', str(f))
    nat.load.cache_clear()
    try:
        areas = nat.load()[0]
        assert [(a['code'], a['name'], a['type']) for a in areas] == [('PT1', 'Serra', 'B')]
    finally:
        nat.load.cache_clear()


# Vorbereitung der Datei
def test_natura_datei_umwandeln(tmp_path):
    import geopandas as gpd
    g = gpd.GeoDataFrame({
        'SITECODE': ['PTCON0001', 'ES0000001', 'PTZPE0001', 'PTCON0002'],
        'SITENAME': ['Serra', 'Madrid', 'Meer', 'Azoren'],
        'SITETYPE': ['B', 'B', 'A', 'B'],
        'MARINE_PCT': [0.0, 0.0, 100.0, 0.0]},
        geometry=[box(-8.2, 39.7, -8.0, 39.9), box(-4, 40, -3.9, 40.1),
                  box(-10, 37, -9.9, 37.1), box(-28, 38, -27.9, 38.1)], crs=4326)
    src = tmp_path / 'eea.gpkg'
    g.to_file(src, driver='GPKG')
    dst = tmp_path / 'pt.geojson'
    assert prepare_natura.convert(str(src), str(dst)) == 1
    feats = json.loads(dst.read_text(encoding='utf-8'))['features']
    assert feats[0]['properties'] == {'SITECODE': 'PTCON0001', 'SITENAME': 'Serra', 'SITETYPE': 'B'}


def test_meeresgebiete_fallen_weg_und_kueste_wird_abgeschnitten(tmp_path):
    import geopandas as gpd
    g = gpd.GeoDataFrame({
        'SITECODE': ['PT_LAND', 'PT_MEER', 'PT_KUESTE'], 'SITENAME': ['Land', 'Meer', 'Kueste']},
        geometry=[box(-8.2, 39.7, -8.0, 39.9), box(-9.55, 40.0, -8.6, 40.1),
                  box(-9.3, 40.0, -8.3, 40.1)], crs=4326)
    src = tmp_path / 'e.gpkg'
    g.to_file(src, driver='GPKG')
    dst = tmp_path / 'pt.geojson'
    assert prepare_natura.convert(str(src), str(dst)) == 2
    from shapely.geometry import shape
    feats = {f['properties']['SITECODE']: shape(f['geometry'])
             for f in json.loads(dst.read_text(encoding='utf-8'))['features']}
    assert sorted(feats) == ['PT_KUESTE', 'PT_LAND']
    assert feats['PT_KUESTE'].bounds[0] > -9.0  # das Meer davor ist weg


# Endpunkte
def test_protected_ohne_datei(tmp_db, tmp_path, monkeypatch):
    monkeypatch.setattr(nat, 'FILE', str(tmp_path / 'fehlt.geojson'))
    r = TestClient(app).get('/protected').json()
    assert r['available'] is False and r['geojson']['features'] == []


def test_protected_mit_datei(natura, tmp_db):
    r = TestClient(app).get('/protected').json()
    assert r['available'] is True
    props = [f['properties'] for f in r['geojson']['features']]
    assert [p['code'] for p in props] == ['PTA', 'PTB'] and props[0]['name'] == 'Serra A'


def test_alarm_endpunkt_nur_bei_beruehrung(natura, tmp_db, monkeypatch):
    c = TestClient(app)
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    assert c.get('/protected-alerts').json() == {'available': True, 'alerts': []}
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    j = c.get('/protected-alerts').json()
    assert j['available'] is True and j['alerts']
    a = j['alerts'][0]
    assert a['area_code'] == 'PTA' and a['hours'] == 0 and a['estimate'] is True


def test_kein_alarm_weit_weg(natura, tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds(5))
    tmp_db.upsert([make_event('f', 'fire', 38.0, -8.5, 5)])
    assert TestClient(app).get('/protected-alerts').json()['alerts'] == []


def test_alarm_ohne_datei(tmp_db, tmp_path, monkeypatch):
    monkeypatch.setattr(nat, 'FILE', str(tmp_path / 'fehlt.geojson'))
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: winds())
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    assert TestClient(app).get('/protected-alerts').json() == {'available': False, 'alerts': []}


def test_alte_tier_endpunkte_sind_weg():
    c = TestClient(app)
    for path in ('/wildlife', '/habitat', '/refuge'):
        assert c.get(path).status_code == 404
