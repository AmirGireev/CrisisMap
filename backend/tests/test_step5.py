# Tests für Wind, Brandherde, Ausbreitungsmodell und /forecast (ohne Internet).
import math

import httpx
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Point

from app import db, services
from app.main import app
from app.models import clusters, fire_spread as fs, weather

LAT, LON = 39.8, -8.0


def pt(lat, lon, sev=5.0):
    return {'lat': lat, 'lon': lon, 'severity': sev}


# Plausibilität (Guide 5.6)
def test_wind_aus_west_zieht_nach_osten():
    c = fs.ellipse(LAT, LON, 20, 270, 6).centroid
    assert c.x > LON + 0.05 and abs(c.y - LAT) < 0.02


def test_wind_aus_nord_zieht_nach_sueden():
    c = fs.ellipse(LAT, LON, 20, 0, 6).centroid
    assert c.y < LAT - 0.05 and abs(c.x - LON) < 0.02


def test_wind_aus_ost_und_sued():
    assert fs.ellipse(LAT, LON, 20, 90, 6).centroid.x < LON - 0.05
    assert fs.ellipse(LAT, LON, 20, 180, 6).centroid.y > LAT + 0.05


def test_doppelter_wind_laenger():
    def laenge(w):
        x0, y0, x1, y1 = fs.ellipse(LAT, LON, w, 270, 6).bounds
        return x1 - x0
    assert laenge(40) > 1.5 * laenge(20)


def test_laenger_bei_mehr_stunden():
    assert fs.ellipse(LAT, LON, 20, 270, 12).area > 3 * fs.ellipse(LAT, LON, 20, 270, 6).area


def test_ellipse_start_am_herd():
    assert fs.ellipse(LAT, LON, 20, 270, 6).distance(Point(LON, LAT)) < 0.01


def test_feuer_geht_auch_etwas_gegen_den_wind():
    # Wind aus West: vorn (Osten) weit, hinten (Westen) kurz, aber nicht null
    x0, _, x1, _ = fs.ellipse(LAT, LON, 20, 270, 6).bounds
    vorn, hinten = x1 - LON, LON - x0
    assert hinten > 0.0005 and vorn > 3 * hinten


def test_schwacher_wind_gibt_runde_zone():
    x0, y0, x1, y1 = fs.ellipse(LAT, LON, 0, 270, 6).bounds
    kx = math.cos(math.radians(LAT))
    assert abs((x1 - x0) * kx - (y1 - y0)) < 0.002
    assert abs((x1 - LON) - (LON - x0)) < 1e-6


def test_gegen_den_wind_waechst_mit_der_zeit():
    def hinten(h):
        return LON - fs.ellipse(LAT, LON, 10, 270, h).bounds[0]
    assert hinten(12) > 1.8 * hinten(6) > 0


def cluster():
    return clusters.fire_clusters([pt(LAT, LON)])[0]


def winds(speed=20, direction=270, n=24):
    return [(speed, direction)] * n


def test_moegliche_zone_enthaelt_kern():
    for h in (3, 6, 12):
        core, possible, _ = fs.band(cluster(), winds(), h)
        assert possible.buffer(1e-9).contains(core)


def test_band_wird_mit_der_zeit_breiter():
    def verhaeltnis(h):
        core, possible, _ = fs.band(cluster(), winds(), h)
        return possible.area / core.area
    assert verhaeltnis(12) > verhaeltnis(3) > 1


def test_stunde_null_ist_nur_der_herd():
    core, possible, _ = fs.band(cluster(), winds(), 0)
    assert core.equals(possible)
    assert core.area < 0.001


def test_mittel_wind_richtung_um_norden():
    spd, d = fs.mean_wind([(10, 350), (10, 10)], 2)
    assert spd == 10 and (d < 1 or d > 359)


def test_mittel_wind_ohne_daten():
    assert fs.mean_wind([], 3) == (0, 0)


def test_windstille_gibt_kleine_zone():
    core, possible, _ = fs.band(cluster(), winds(0), 6)
    assert core.area < 0.02


# Brandherde
def test_hotspots_nah_werden_ein_herd():
    out = clusters.fire_clusters([pt(40.0, -8.0), pt(40.005, -8.0), pt(40.01, -8.0)])
    assert len(out) == 1 and out[0]['frp'] == 15.0


def test_hotspots_weit_werden_getrennt():
    out = clusters.fire_clusters([pt(40.0, -8.0), pt(40.2, -8.0)])
    assert len(out) == 2


def test_cluster_leer_und_stabile_id():
    assert clusters.fire_clusters([]) == []
    a = clusters.fire_clusters([pt(40.0, -8.0)])[0]['id']
    b = clusters.fire_clusters([pt(40.0, -8.0)])[0]['id']
    assert a == b


# Wind holen
class Resp:
    def __init__(self, data, status=200):
        self.data, self.status = data, status

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status >= 400:
            raise httpx.HTTPStatusError('x', request=None, response=None)


@pytest.fixture(autouse=True)
def leerer_cache():
    weather._cache.clear()


def test_wind_parst_und_merkt_sich(monkeypatch):
    calls = []

    def fake(url, params=None, timeout=None):
        calls.append(params)
        return Resp({'hourly': {'wind_speed_10m': [10, None], 'wind_direction_10m': [90, 370]}})
    monkeypatch.setattr(weather.httpx, 'get', fake)
    assert weather.wind_forecast(40.01, -8.02) == [(10.0, 90.0), (0.0, 10.0)]
    weather.wind_forecast(40.04, -8.04)
    assert len(calls) == 1
    assert calls[0]['latitude'] == 40.0


def test_wind_fehler(monkeypatch):
    monkeypatch.setattr(weather.httpx, 'get', lambda *a, **k: Resp({}, 500))
    with pytest.raises(httpx.HTTPStatusError):
        weather.wind_forecast(40.0, -8.0)
    monkeypatch.setattr(weather.httpx, 'get', lambda *a, **k: Resp(
        {'hourly': {'wind_speed_10m': [], 'wind_direction_10m': []}}))
    with pytest.raises(ValueError):
        weather.wind_forecast(41.0, -8.0)


# Service und Endpunkt
def test_build_forecast(monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, h: winds())
    out = services.build_forecast([pt(LAT, LON)])
    assert [f['hours'] for f in out] == [0, 3, 6, 12]
    assert abs(out[2]['spread_bearing'] - 90) < 1


def test_speed_und_turn_faktor(monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, h: winds())
    normal = services.build_forecast([pt(LAT, LON)], hours=(6,))[0]
    schnell = services.build_forecast([pt(LAT, LON)], hours=(6,), speed_factor=2)[0]
    gedreht = services.build_forecast([pt(LAT, LON)], hours=(6,), turn_deg=90)[0]
    assert schnell['core'].area > normal['core'].area
    assert abs(gedreht['spread_bearing'] - 180) < 1


def test_max_20_herde(monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, h: winds())
    punkte = [pt(37.5 + i * 0.2, -8.0) for i in range(25)]
    out = services.build_forecast(punkte, hours=(3,))
    assert len({f['cluster'] for f in out}) == 20


def test_herd_ohne_wind_wird_uebersprungen(monkeypatch):
    def mal_so(lat, lon, h):
        if lat > 40:
            raise RuntimeError('kaputt')
        return winds()
    monkeypatch.setattr(services, 'wind_forecast', mal_so)
    out = services.build_forecast([pt(39.0, -8.0), pt(41.0, -8.0)], hours=(3,))
    assert len({f['cluster'] for f in out}) == 1


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 't.db'))
    return db


def test_forecast_endpoint(tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, h: winds())
    tmp_db.init()
    from tests.conftest import make_event
    tmp_db.upsert([make_event('f1', 'fire', LAT, LON, 5),
                   make_event('q1', 'earthquake', 37.0, -10.0, 3)])
    r = TestClient(app).get('/forecast')
    assert r.status_code == 200
    feats = r.json()['features']
    assert len(feats) == 8
    assert {f['properties']['band'] for f in feats} == {'core', 'possible'}
    assert all(f['properties']['estimate'] is True for f in feats)
    assert {f['properties']['hours'] for f in feats} == {0, 3, 6, 12}


def test_forecast_ohne_braende(tmp_db):
    assert TestClient(app).get('/forecast').json()['features'] == []
