# Tests für Ort am Ereignis, Abrufzeit (/status) und Wind in der Prognose.
import json

import pytest
from fastapi.testclient import TestClient

from app import db, services
from app.main import app
from app.routing import places
from tests.conftest import make_event

LAT, LON = 39.8, -8.0


@pytest.fixture
def orte(tmp_path, monkeypatch):
    f = tmp_path / 'p.json'
    f.write_text(json.dumps([{'name': 'Sertã', 'lon': -8.1, 'lat': 39.8}, {'name': 'Lisboa', 'lon': -9.14, 'lat': 38.72},
                             {'name': 'kaputt'}]))
    monkeypatch.setattr(places, 'PLACES_FILE', str(f))
    places._read.cache_clear()
    places._coords.cache_clear()
    yield f
    places._read.cache_clear()
    places._coords.cache_clear()


def test_naechster_ort_mit_abstand(orte):
    r = places.nearest_place(LAT, LON)
    assert r['name'] == 'Sertã' and r['km'] == pytest.approx(8.5, abs=0.3)
    assert places.nearest_place(38.7, -9.1)['name'] == 'Lisboa'


def test_ohne_ortsliste_kein_ort(tmp_path, monkeypatch):
    monkeypatch.setattr(places, 'PLACES_FILE', str(tmp_path / 'fehlt.json'))
    assert places.nearest_place(LAT, LON) is None


def test_brand_bekommt_ort_andere_nicht(tmp_db, orte):
    tmp_db.upsert([make_event('f1', 'fire', LAT, LON, 5), make_event('q1', 'earthquake', 37.0, -10.0, 3)])
    feats = {f['properties']['id']: f['properties'] for f in TestClient(app).get('/events').json()['features']}
    assert feats['f1']['near']['name'] == 'Sertã'
    assert 'near' not in feats['q1']


def test_status_ohne_abruf(tmp_db):
    assert TestClient(app).get('/status').json() == {'last_ingest': None}


def test_status_nach_abruf(tmp_db):
    tmp_db.save_result('ingest', {'usgs': 0})
    zeit = TestClient(app).get('/status').json()['last_ingest']
    assert zeit.endswith('Z') and zeit.startswith('20')


def test_abruf_merkt_sich_die_zeit(tmp_db, monkeypatch):
    from app.ingest import run as run_mod
    for quelle in (run_mod.usgs, run_mod.firms, run_mod.gdacs):
        monkeypatch.setattr(quelle, 'fetch', lambda: [])
    monkeypatch.setattr(run_mod.precompute, 'run', lambda: {'state': 'no_fire'})
    run_mod.run()
    assert tmp_db.load_result('ingest') is not None


def test_prognose_enthaelt_wind(tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, h: [(12.0, 270.0)] * 24)
    tmp_db.upsert([make_event('f1', 'fire', LAT, LON, 5)])
    feats = TestClient(app).get('/forecast').json()['features']
    assert feats and all(f['properties']['wind_kmh'] == 12.0 and f['properties']['wind_from'] == 270 for f in feats)
