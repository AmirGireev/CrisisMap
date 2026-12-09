# Tests für den Vergleich echter und berechneter Brandflächen (kleine Beispiele, kein Internet).
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from shapely.geometry import Point, box, shape

from app.main import app
from app.schema import ValidationCase
from app.validation import metrics, prepare_validation

LAT, LON = 39.9, -8.2


def winds(speed=15, d=270):
    return [(speed, d)] * 24


def meta():
    return {'id': 'test', 'name': 'Test fire', 'start': '2017-06-17T14:00:00Z', 'lat': LAT, 'lon': LON,
            'source': 'Test data'}


def test_gleiche_flaeche_ist_vollstaendig_gedeckt():
    a = box(-8.3, 39.8, -8.1, 40.0)
    s = metrics.compare(a, a)
    assert s['covered_pct'] == pytest.approx(100)
    assert s['unburnt_pct'] == pytest.approx(0, abs=1e-6)
    assert s['real_km2'] == pytest.approx(s['estimate_km2'])


def test_halbe_deckung_und_zu_viel_vorhergesagt():
    real = box(-8.3, 39.8, -8.1, 40.0)
    zone = box(-8.3, 39.8, -8.2, 40.0)
    s = metrics.compare(real, zone)
    assert s['covered_pct'] == pytest.approx(50, abs=0.5)
    assert s['unburnt_pct'] == pytest.approx(0, abs=0.5)
    big = metrics.compare(zone, real)
    assert big['covered_pct'] == pytest.approx(100, abs=0.5)
    assert big['unburnt_pct'] == pytest.approx(50, abs=0.5)


def test_kein_treffer_ist_null_prozent():
    s = metrics.compare(box(-8.3, 39.8, -8.2, 39.9), box(-7.0, 38.0, -6.9, 38.1))
    assert s['covered_pct'] == 0
    assert s['unburnt_pct'] == 100


def test_flaeche_in_km2_stimmt_ungefaehr():
    s = metrics.compare(box(-8.2, 39.9, -8.1, 40.0), box(-8.2, 39.9, -8.1, 40.0))
    assert 90 < s['real_km2'] < 100


def test_zone_enthaelt_den_startpunkt_und_waechst_mit_dem_wind():
    small = metrics.model_zone(LAT, LON, winds(5))
    big = metrics.model_zone(LAT, LON, winds(30))
    assert small.contains(Point(LON, LAT))
    assert big.area > small.area


def test_fall_bauen_hat_alle_felder_und_passt_zum_vertrag():
    real = box(-8.3, 39.8, -8.1, 40.0)
    case = metrics.build_case(meta(), real, winds())
    ValidationCase(**case)
    assert case['hours'] == 12 and case['estimate'] is True
    assert 0 <= case['covered_pct'] <= 100 and 0 <= case['unburnt_pct'] <= 100
    assert case['wind_from'] == 270


def test_vertrag_lehnt_falsche_werte_ab():
    real = box(-8.3, 39.8, -8.1, 40.0)
    case = metrics.build_case(meta(), real, winds())
    with pytest.raises(ValidationError):
        ValidationCase(**{**case, 'covered_pct': 120})
    with pytest.raises(ValidationError):
        ValidationCase(**{**case, 'extra': 1})
    with pytest.raises(ValidationError):
        ValidationCase(**{**case, 'estimate': False})


@pytest.fixture
def sample_file(tmp_path, monkeypatch):
    real = box(-8.3, 39.8, -8.1, 40.0)
    f = tmp_path / 'validation.json'
    f.write_text(json.dumps({'cases': [metrics.build_case(meta(), real, winds())]}), encoding='utf-8')
    monkeypatch.setattr(metrics, 'FILE', str(f))
    metrics.load.cache_clear()
    yield f
    metrics.load.cache_clear()


def test_endpunkt_liefert_faelle(sample_file):
    r = TestClient(app).get('/validation').json()
    assert r['available'] is True and len(r['cases']) == 1
    c = r['cases'][0]
    assert c['estimate'] is True
    assert shape(c['real']).is_valid and shape(c['modeled']).is_valid and shape(c['modeled_likely']).is_valid
    assert shape(c['modeled']).contains(shape(c['modeled_likely']).buffer(-1e-4))


def test_endpunkt_ohne_datei(tmp_path, monkeypatch):
    monkeypatch.setattr(metrics, 'FILE', str(tmp_path / 'fehlt.json'))
    metrics.load.cache_clear()
    monkeypatch.setattr(metrics, 'SUMMARY_FILE', str(tmp_path / 'fehlt2.json'))
    metrics.load_summary.cache_clear()
    assert TestClient(app).get('/validation').json() == {'available': False, 'cases': [], 'summary': None}


def test_endpunkt_liefert_durchschnitt(sample_file, tmp_path, monkeypatch):
    f = tmp_path / 'summary.json'
    f.write_text(json.dumps({'n': 40, 'wind': 'best_match', 'covered_pct': 61.5, 'unburnt_pct': 70.0, 'iou_pct': 33.0}), encoding='utf-8')
    monkeypatch.setattr(metrics, 'SUMMARY_FILE', str(f))
    metrics.load_summary.cache_clear()
    r = TestClient(app).get('/validation').json()
    metrics.load_summary.cache_clear()
    assert r['summary']['n'] == 40 and r['summary']['estimate'] is True


def test_kaputter_durchschnitt_wird_ignoriert(tmp_path, monkeypatch):
    f = tmp_path / 'summary.json'
    f.write_text('{"n": 0}', encoding='utf-8')
    monkeypatch.setattr(metrics, 'SUMMARY_FILE', str(f))
    metrics.load_summary.cache_clear()
    assert metrics.load_summary() is None
    metrics.load_summary.cache_clear()


def test_echte_datei_hat_kleine_und_grosse_brande_in_portugal():
    metrics.load.cache_clear()
    if not metrics.has_file():
        pytest.skip('Keine Prüf-Datei')
    cases = metrics.load()
    assert len(cases) >= 2 and all('2017' not in c['name'] for c in cases)
    for c in cases:
        z = shape(c['real'])
        assert -9.6 < z.centroid.x < -6.1 and 36.9 < z.centroid.y < 42.2
        assert c['real_km2'] > 1 and c['estimate_km2'] > 1
        ValidationCase(**c)


def test_skript_schreibt_datei(tmp_path):
    def fire(i):
        lon = -8.0 + i * 0.3
        return {'id': f'x{i}', 'name': 'Ort, Teil', 'year': 2022, 'area_km2': 5.0 + i, 'hours': 6, 't0': '2022-07-10T12:00:00Z',
                'start': '2022-07-10T11:00:00Z', 'winds': {'best_match': [[12, 270]] * 16},
                'hotspots': [{'lat': 39.8, 'lon': lon, 'severity': 1.0}],
                'real': {'type': 'Polygon', 'coordinates': [[[lon - 0.02, 39.78], [lon + 0.03, 39.78], [lon + 0.03, 39.83], [lon - 0.02, 39.78]]]},
                'fwi': None}
    src = tmp_path / 'small.json'
    src.write_text(json.dumps({'fires': [fire(i) for i in range(9)]}), encoding='utf-8')
    dst = tmp_path / 'out.json'
    prepare_validation.convert(str(src), str(tmp_path / 'fehlt.json'), str(dst))
    assert len(json.loads(dst.read_text(encoding='utf-8'))['cases']) == 3
