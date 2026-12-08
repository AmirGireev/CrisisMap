# Tests für Trockenheit (Fire Weather Index), einstellbare Modell-Werte und das Eichen an echten Bränden (Beispieldaten, kein Internet).
import json
from dataclasses import replace
from datetime import datetime, timezone

import pytest
from shapely.geometry import Point, mapping

from app import services
from app.models import clusters, fire_spread as fs, fwi, weather
from app.validation import benchmark, calibrate, prepare_fwi

LAT, LON = 39.9, -8.2


# Fire Weather Index
def test_fwi_erster_tag_stimmt_mit_dem_bekannten_beispiel():
    r = fwi.run([{'month': 4, 'temp': 17, 'rh': 42, 'wind': 25, 'rain': 0}])
    assert r['ffmc'] == pytest.approx(87.692, abs=0.01)
    assert r['dmc'] == pytest.approx(8.545, abs=0.01)
    assert r['dc'] == pytest.approx(19.013, abs=0.01)
    assert r['isi'] == pytest.approx(10.853, abs=0.01)
    assert r['bui'] == pytest.approx(8.49, abs=0.01)
    assert r['fwi'] == pytest.approx(10.096, abs=0.01)


def day(**kw):
    return {'month': 7, 'temp': 30, 'rh': 25, 'wind': 15, 'rain': 0, **kw}


def test_trockene_heisse_tage_machen_trockener_und_regen_macht_feuchter():
    dry = fwi.run([day()] * 20)
    wet = fwi.run([day()] * 19 + [day(rain=30, rh=90, temp=15)])
    assert dry['ffmc'] > wet['ffmc'] and dry['dc'] > wet['dc'] and dry['fwi'] > wet['fwi']
    assert 0 <= dry['ffmc'] <= 101


def test_fwi_ohne_tage_ist_leer_und_ungueltige_werte_stuerzen_nicht_ab():
    assert fwi.run([]) is None
    r = fwi.run([day(rh=140, wind=-5, rain=-1)])
    assert all(v == v for v in r.values())


def test_trockenheits_faktor_ohne_werte_oder_ohne_gewicht_ist_eins():
    codes = fwi.run([day()] * 20)
    assert fwi.dry_factor(None, 1, 1) == 1.0
    assert fwi.dry_factor(codes, 0, 0) == 1.0


def test_trockenheits_faktor_waechst_mit_der_trockenheit_und_ist_begrenzt():
    dry, wet = fwi.run([day()] * 30), fwi.run([day(rh=95, temp=10, rain=5)] * 30)
    assert fwi.dry_factor(dry, 1, 0) > fwi.dry_factor(wet, 1, 0)
    assert fwi.dry_factor(dry, 1, 1) > fwi.dry_factor(wet, 1, 1)
    assert fwi.FACTOR_MIN <= fwi.dry_factor(wet, 3, 3) <= fwi.dry_factor(dry, 3, 3) <= fwi.FACTOR_MAX


# Wetter-Abruf
def hourly(days=3, temp=30.0):
    times = [f'2022-07-{10 + d:02d}T{h:02d}:00' for d in range(days) for h in range(24)]
    n = len(times)
    return {'time': times, 'temperature_2m': [temp] * n, 'relative_humidity_2m': [30.0] * n,
            'wind_speed_10m': [10.0] * n, 'precipitation': [0.5] * n}


def test_mittagswerte_mit_regen_der_letzten_24_stunden():
    d = weather.noon_days(hourly())
    # Erster Tag hat keine 24 Stunden davor
    assert len(d) == 2 and d[0]['rain'] == pytest.approx(12.0) and d[0]['month'] == 7


def test_mittagswerte_bis_zu_einem_zeitpunkt_und_ohne_luecken():
    h = hourly()
    until = datetime(2022, 7, 11, 13, tzinfo=timezone.utc)
    assert len(weather.noon_days(h, until)) == 1
    h['temperature_2m'][36] = None
    assert len(weather.noon_days(h)) == 1


class Resp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def test_fire_weather_holt_einmal_und_merkt_es_sich(monkeypatch):
    calls = []
    monkeypatch.setattr(weather.httpx, 'get', lambda *a, **k: calls.append(k) or Resp({'hourly': hourly(5)}))
    weather._cache.clear()
    a = weather.fire_weather(LAT, LON)
    b = weather.fire_weather(LAT + 0.01, LON)
    assert a is b and len(calls) == 1 and calls[0]['params']['past_days'] == weather.FWI_DAYS
    weather._cache.clear()


def test_fire_weather_ohne_tage_meldet_fehler(monkeypatch):
    monkeypatch.setattr(weather.httpx, 'get', lambda *a, **k: Resp({'hourly': hourly(1)}))
    weather._cache.clear()
    with pytest.raises(ValueError):
        weather.fire_weather(LAT, LON)
    weather._cache.clear()


# Einstellbare Werte
def cl():
    return clusters.fire_clusters([{'lat': LAT, 'lon': LON, 'severity': 5, 'ts': None}])[0]


def test_ohne_datei_gelten_die_grundwerte(tmp_path):
    assert fs.load_params(str(tmp_path / 'fehlt.json')) == fs.Params()
    assert fs.PARAMS == fs.Params()


def test_datei_wird_gelesen_und_unsinn_abgelehnt(tmp_path):
    f = tmp_path / 'p.json'
    f.write_text(json.dumps({'k_base': 0.2, 'g_ffmc': 1.5, 'unbekannt': 7}), encoding='utf-8')
    p = fs.load_params(str(f))
    assert p.k_base == 0.2 and p.g_ffmc == 1.5 and p.k_wind == fs.K_WIND
    f.write_text(json.dumps({'k_base': -1}), encoding='utf-8')
    assert fs.load_params(str(f)) == fs.Params()
    f.write_text('kein json', encoding='utf-8')
    assert fs.load_params(str(f)) == fs.Params()


def test_trockener_brennstoff_macht_die_zone_groesser():
    w = [(15, 270)] * 24
    normal = fs.band(cl(), w, 6, 1.0)[0].area
    dry = fs.band(cl(), w, 6, 2.0)[0].area
    assert dry > 2 * normal


def test_groessere_werte_machen_die_zone_groesser_und_die_breite_die_moegliche_zone():
    w = [(15, 270)] * 24
    base = fs.Params()
    assert fs.band(cl(), w, 6, 1.0, replace(base, k_base=0.3))[0].area > fs.band(cl(), w, 6, 1.0, base)[0].area
    narrow = fs.band(cl(), w, 6, 1.0, replace(base, dir_scale=0.5, spd_scale=0.5))[1].area
    wide = fs.band(cl(), w, 6, 1.0, replace(base, dir_scale=2, spd_scale=2))[1].area
    assert wide > narrow


def test_sehr_breite_einstellung_bleibt_gueltig():
    w = [(15, 270)] * 24
    core, possible, _ = fs.band(cl(), w, 12, 1.0, fs.Params(dir_scale=3, spd_scale=3))
    assert possible.is_valid and possible.contains(Point(LON, LAT)) and possible.area >= core.area


def test_kern_nur_ist_derselbe_wie_in_band():
    w = [(15, 270)] * 24
    assert fs.core_zone(cl(), w, 6).equals_exact(fs.band(cl(), w, 6)[0], 1e-9)


def test_vorhersage_nutzt_trockenheit_nur_mit_gewicht(monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, n: [(15, 270)] * 24)
    monkeypatch.setattr(services, 'fire_weather', lambda lat, lon: fwi.run([day()] * 30))
    pts = [{'lat': LAT, 'lon': LON, 'severity': 5, 'ts': None}]
    base = services.build_forecast(pts, hours=(6,))[0]['core'].area
    monkeypatch.setattr(services, 'PARAMS', fs.Params(g_ffmc=2.0))
    assert services.build_forecast(pts, hours=(6,))[0]['core'].area > base


def test_vorhersage_laeuft_ohne_wetterdaten_weiter(monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda lat, lon, n: [(15, 270)] * 24)
    monkeypatch.setattr(services, 'PARAMS', fs.Params(g_ffmc=2.0))
    out = services.build_forecast([{'lat': LAT, 'lon': LON, 'severity': 5, 'ts': None}], hours=(6,))
    assert len(out) == 1 and out[0]['core'].area > 0


# Trockenheit für die Test-Brände
def test_trockenheit_wird_nachgeladen_und_fertige_werden_uebersprungen(tmp_path):
    fires = [{'id': 'a', 'hotspots': [{'lat': LAT, 'lon': LON, 'severity': 1}], 't0': '2022-07-10T13:00:00Z'},
             {'id': 'b', 'hotspots': [{'lat': LAT, 'lon': LON, 'severity': 1}], 't0': '2022-07-10T13:00:00Z', 'fwi': {'ffmc': 1}}]
    f = tmp_path / 'b.json'
    f.write_text(json.dumps({'fires': fires, 'skipped': {}}), encoding='utf-8')
    calls = []
    prepare_fwi.convert(str(f), lambda lat, lon, t0: calls.append(t0) or {'ffmc': 90.0})
    out = json.loads(f.read_text(encoding='utf-8'))['fires']
    assert len(calls) == 1 and out[0]['fwi'] == {'ffmc': 90.0} and out[1]['fwi'] == {'ffmc': 1}


def test_wetter_fehler_bei_einem_brand_laesst_ihn_ohne_trockenheit(tmp_path):
    f = tmp_path / 'b.json'
    f.write_text(json.dumps({'fires': [{'id': 'a', 'hotspots': [{'lat': LAT, 'lon': LON, 'severity': 1}],
                                         't0': '2022-07-10T13:00:00Z'}]}), encoding='utf-8')

    def boom(lat, lon, t0):
        raise RuntimeError('x')

    prepare_fwi.convert(str(f), boom)
    assert json.loads(f.read_text(encoding='utf-8'))['fires'][0]['fwi'] is None


# Eichen
TRUE = fs.Params(k_base=0.25, k_wind=0.2)


def synthetic(n=6):
    fires = []
    for i in range(n):
        lat, lon = LAT + 0.1 * (i % 3), LON + 0.1 * (i // 3)
        spots = [{'lat': lat, 'lon': lon, 'severity': 5}]
        winds = [[10 + 3 * i, (90 * i) % 360]] * 16
        f = {'id': f'f{i}', 'hours': 6, 'hotspots': spots, 'winds': {'w': winds}, 'real': None, 'fwi': None}
        pts = [{**s, 'ts': None} for s in spots]
        zone = fs.core_zone(clusters.fire_clusters(pts)[0], [tuple(w) for w in winds], 6, 1.0, TRUE)
        f['real'] = mapping(zone)
        fires.append(f)
    return fires


def test_aufteilung_ist_fest_und_jeder_dritte_pruft():
    train, test = calibrate.split(synthetic(6))
    assert len(train) == 4 and len(test) == 2
    assert [f['id'] for f in test] == ['f0', 'f3']


def test_eichen_findet_die_richtigen_werte_besser_als_die_grundwerte():
    fires = synthetic()
    prep = calibrate.prepare(fires, 'w')
    before = calibrate.core_iou(prep, fs.Params())
    p = calibrate.fit_core(prep, fs.Params(), rounds=5, log=lambda *a: None)
    assert calibrate.core_iou(prep, p) > max(before + 10, 85)


def test_breite_erreicht_die_ziel_abdeckung():
    prep = calibrate.prepare(synthetic(), 'w')
    p = calibrate.fit_width(prep, TRUE, target=70)
    assert p.dir_scale in calibrate.WIDTHS and p.dir_scale == p.spd_scale
    assert calibrate.possible_scores(prep, p)['covered_pct'] >= 70


def test_eichen_ohne_passende_windquelle_ist_leer():
    assert calibrate.prepare(synthetic(), 'fehlt') == []


def test_speichern_nur_wenn_es_an_den_pruefbraenden_besser_ist(tmp_path, monkeypatch):
    f = tmp_path / 'b.json'
    f.write_text(json.dumps({'fires': synthetic(6)}), encoding='utf-8')
    out = tmp_path / 'werte.json'
    monkeypatch.setattr(calibrate, 'PARAMS_FILE', str(out))
    monkeypatch.setattr(calibrate, 'WIDTHS', [1.0, 2.0])
    p, better = calibrate.main('w', True, str(f))
    assert better and json.loads(out.read_text(encoding='utf-8'))['k_base'] == pytest.approx(p.k_base, abs=1e-3)
    out.unlink()
    monkeypatch.setattr(calibrate, 'MIN_GAIN', 1000)
    assert calibrate.main('w', True, str(f))[1] is False and not out.exists()


def test_benchmark_nutzt_trockenheit_der_brande():
    f = synthetic(1)[0]
    f['fwi'] = fwi.run([day()] * 30)
    plain = benchmark.zone(f, 'w', fs.band, 'core', fs.Params()).area
    dry = benchmark.zone(f, 'w', fs.band, 'core', fs.Params(g_ffmc=2.0)).area
    assert dry > plain
