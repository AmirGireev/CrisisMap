# Tests für den fairen Test mit vielen Bränden und für die Stunden-Ausbreitung (kleine Beispiele, kein Internet).
import json
from datetime import datetime, timezone

import numpy as np
import pytest
import shapely
from shapely.geometry import Point, box, mapping

from app.models import clusters, fire_spread as fs
from app.validation import benchmark, prepare_benchmark as pb

LAT, LON = 39.9, -8.2


def spot(lat=LAT, lon=LON):
    return {'lat': lat, 'lon': lon, 'severity': 5, 'ts': None}


def fire(winds=None, hours=6):
    return {'id': 't-1', 'name': 'Test', 'year': 2022, 'area_km2': 20, 'hours': hours,
            'hotspots': [{'lat': LAT, 'lon': LON, 'severity': 5}, {'lat': LAT + 0.004, 'lon': LON, 'severity': 5}],
            'winds': winds or {'m': [[20, 270]] * 16}, 'real': mapping(box(LON - 0.05, LAT - 0.05, LON + 0.15, LAT + 0.05))}


# Stunden-Ausbreitung
def test_summe_von_zwei_formen_ist_die_huelle_aller_paarsummen():
    p = fs._convex(fs.ellipse_km(20, 270, 1, 15))
    q = fs._convex(fs.ellipse_km(10, 0, 1, 15))
    got = shapely.Polygon(fs._minkowski(p, q))
    sums = np.array([a + b for a in p for b in q])
    assert got.area == pytest.approx(shapely.convex_hull(shapely.multipoints(sums)).area, rel=1e-9)


def test_gleicher_wind_wie_eine_grosse_ellipse():
    cl = clusters.fire_clusters([spot()])[0]
    core, _, _ = fs.band(cl, [(20, 270)] * 24, 6)
    one = fs.ellipse(LAT, LON, 20, 270, 6)
    assert core.area == pytest.approx(one.area, rel=0.25)
    assert core.bounds[0] == pytest.approx(one.bounds[0], abs=0.02)


def test_windwechsel_zieht_das_feuer_in_beide_richtungen():
    cl = clusters.fire_clusters([spot()])[0]
    winds = [(20, 270)] * 6 + [(20, 180)] * 6
    core, _, _ = fs.band(cl, winds, 12)
    x0, y0, x1, y1 = core.bounds
    # Erst nach Osten, dann nach Norden
    assert x1 > LON + 0.05 and y1 > LAT + 0.05
    assert core.contains(Point(LON, LAT))


def test_zone_ist_gueltig_und_ein_stueck():
    cl = clusters.fire_clusters([spot()])[0]
    winds = [(5 + 3 * i % 20, (i * 47) % 360) for i in range(24)]
    for h in (3, 6, 12):
        core, possible, _ = fs.band(cl, winds, h)
        assert core.is_valid and possible.is_valid and possible.geom_type == 'Polygon'
        assert possible.buffer(1e-9).contains(core)


def test_weniger_winddaten_als_stunden_nimmt_den_letzten_wert():
    cl = clusters.fire_clusters([spot()])[0]
    core, _, _ = fs.band(cl, [(20, 270)], 6)
    assert core.area > 0.005


# Vergleich
def test_zone_enthaelt_die_hotspots_und_wertung_ist_in_prozent():
    f = fire()
    z = benchmark.zone(f, 'm')
    assert z.contains(Point(LON, LAT))
    s = benchmark.score(f, 'm')
    assert all(0 <= s[k] <= 100 for k in benchmark.METRICS)


def test_alter_und_neuer_stand_ergeben_aehnliche_zonen_bei_gleichem_wind():
    f = fire()
    old = benchmark.zone(f, 'm', benchmark.band_mean)
    new = benchmark.zone(f, 'm', fs.band)
    assert new.area == pytest.approx(old.area, rel=0.5)


def test_tabelle_hat_beide_modelle_je_windquelle():
    f = fire({'a': [[20, 270]] * 16, 'b': [[10, 90]] * 16})
    table = benchmark.run([f, {**f, 'id': 't-2'}])
    assert set(table) == {(m, w) for m in benchmark.MODELS for w in ('a', 'b')}
    assert table[('hourly wind', 'a')]['n'] == 2
    # Wind aus Westen trifft die Fläche im Osten besser als Wind aus Osten
    assert table[('hourly wind', 'a')]['covered_pct']['median'] > table[('hourly wind', 'b')]['covered_pct']['median']


def test_fehlende_windquelle_zaehlt_nur_vorhandene():
    f1 = fire({'a': [[20, 270]] * 16})
    f2 = fire({'a': [[20, 270]] * 16, 'b': [[20, 270]] * 16})
    table = benchmark.run([f1, f2])
    assert table[('hourly wind', 'a')]['n'] == 2 and table[('hourly wind', 'b')]['n'] == 1


def test_zusammenfassung_leer_und_laden(tmp_path):
    assert benchmark.summary([]) is None
    p = tmp_path / 'b.json'
    p.write_text(json.dumps({'fires': [fire()]}), encoding='utf-8')
    assert len(benchmark.load(str(p))) == 1


# Daten vorbereiten
def test_icnf_zeit_ist_ortszeit():
    summer = pb.to_utc(int(datetime(2017, 6, 17, 14, 23, tzinfo=timezone.utc).timestamp() * 1000))
    winter = pb.to_utc(int(datetime(2022, 1, 10, 14, 23, tzinfo=timezone.utc).timestamp() * 1000))
    assert summer.hour == 13 and winter.hour == 14


CSV = ('latitude,longitude,frp,confidence,acq_date,acq_time\n'
       f'{LAT},{LON},4.0,n,2022-07-10,1330\n'
       f'{LAT},{LON},9.0,n,2022-07-10,1510\n'
       f'{LAT},{LON},1.0,l,2022-07-10,1330\n'
       '41.0,-7.0,3.0,n,2022-07-10,1330\n')


class Fake:
    def __init__(self, text='', data=None):
        self.text, self._data = text, data

    def json(self):
        return self._data


def test_erste_hotspots_nur_im_brandgebiet(monkeypatch):
    monkeypatch.setattr(pb, 'get', lambda *a, **k: Fake(CSV))
    start = datetime(2022, 7, 10, 12, 0, tzinfo=timezone.utc)
    t0, spots = pb.fetch_hotspots(box(LON - 0.1, LAT - 0.1, LON + 0.1, LAT + 0.1), start, start.replace(hour=23), 'x')
    assert t0.hour == 13 and t0.minute == 30
    assert len(spots) == 1 and spots[0]['severity'] == 4.0


def test_keine_hotspots_gibt_leer(monkeypatch):
    monkeypatch.setattr(pb, 'get', lambda *a, **k: Fake(CSV))
    start = datetime(2022, 7, 11, 12, 0, tzinfo=timezone.utc)
    assert pb.fetch_hotspots(box(0, 0, 1, 1), start, start.replace(hour=23), 'x') == (None, [])


def test_firms_antwort_ohne_tabelle_bricht_ab(monkeypatch):
    monkeypatch.setattr(pb, 'get', lambda *a, **k: Fake('Invalid key'))
    start = datetime(2022, 7, 10, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(RuntimeError):
        pb.fetch_hotspots(box(0, 0, 1, 1), start, start, 'x')


def test_wind_wird_ab_der_erkennungsstunde_gelesen(monkeypatch):
    hourly = {'wind_speed_10m': [float(i) for i in range(48)], 'wind_direction_10m': [90.0] * 48}
    monkeypatch.setattr(pb, 'get', lambda *a, **k: Fake(data={'hourly': hourly}))
    t0 = datetime(2022, 7, 10, 13, 30, tzinfo=timezone.utc)
    w = pb.fetch_wind('best_match', LAT, LON, t0)
    assert len(w) == pb.WIND_HOURS and w[0] == [13.0, 90]


def test_wind_mit_luecken_wird_verworfen(monkeypatch):
    hourly = {'wind_speed_10m_icon_eu': [None] * 48, 'wind_direction_10m_icon_eu': [None] * 48}
    monkeypatch.setattr(pb, 'get', lambda *a, **k: Fake(data={'hourly': hourly}))
    assert pb.fetch_wind('icon_eu', LAT, LON, datetime(2022, 7, 10, 13, tzinfo=timezone.utc)) is None


def one(start_h=12, end_h=23):
    return {'year': 2022, 'layer': 17, 'oid': 1, 'name': 'Test', 'area_ha': 2000,
            'start': datetime(2022, 7, 10, start_h, tzinfo=timezone.utc), 'end': datetime(2022, 7, 10, end_h, tzinfo=timezone.utc)}


def patch_all(monkeypatch, hotspots_t0):
    monkeypatch.setattr(pb, 'fetch_real', lambda layer, oid: box(LON - 0.1, LAT - 0.1, LON + 0.1, LAT + 0.1))
    monkeypatch.setattr(pb, 'fetch_hotspots', lambda *a: (hotspots_t0, [{'lat': LAT, 'lon': LON, 'severity': 4.0}] if hotspots_t0 else []))
    monkeypatch.setattr(pb, 'fetch_wind', lambda m, *a: [[10.0, 270]] * pb.WIND_HOURS if m != 'icon_eu' else None)
    monkeypatch.setattr(pb.time, 'sleep', lambda s: None)


def test_brand_wird_gebaut_mit_stunden_und_windquellen(monkeypatch):
    patch_all(monkeypatch, datetime(2022, 7, 10, 13, tzinfo=timezone.utc))
    fire_, why = pb.build_fire(one(), 'x')
    assert why is None and fire_['hours'] == 10
    assert 'icon_eu' not in fire_['winds'] and 'best_match' in fire_['winds']
    assert fire_['t0'] == '2022-07-10T13:00:00Z'


def test_zu_wenig_zeit_nach_erkennung_wird_uebersprungen(monkeypatch):
    patch_all(monkeypatch, datetime(2022, 7, 10, 22, tzinfo=timezone.utc))
    assert pb.build_fire(one(), 'x') == (None, 'zu kurz nach der Erkennung')


def test_ohne_hotspots_uebersprungen(monkeypatch):
    patch_all(monkeypatch, None)
    assert pb.build_fire(one(), 'x') == (None, 'keine Hotspots')


def test_convert_schreibt_datei_und_nutzt_den_zwischenspeicher(monkeypatch, tmp_path):
    calls = []

    def fake(f, key):
        calls.append(f['oid'])
        return ({'id': 'x', 'hours': 6}, None) if f['oid'] == 1 else (None, 'keine Hotspots')

    monkeypatch.setattr(pb, 'build_fire', fake)
    fires = [one(), {**one(), 'oid': 2}]
    dst, cache = tmp_path / 'b.json', tmp_path / 'cache'
    out = pb.convert(fires, 'key', str(dst), str(cache))
    assert len(out) == 1 and calls == [1, 2]
    assert json.loads(dst.read_text(encoding='utf-8'))['skipped'] == {'keine Hotspots': 1}
    pb.convert(fires, 'key', str(dst), str(cache))
    assert calls == [1, 2]


def test_fehler_bei_einem_brand_stoppt_nicht_alles(monkeypatch, tmp_path):
    def fake(f, key):
        raise RuntimeError('Abruf fehlgeschlagen')

    monkeypatch.setattr(pb, 'build_fire', fake)
    out = pb.convert([one()], 'key', str(tmp_path / 'b.json'), str(tmp_path / 'c'))
    assert out == []
    assert 'Abruf' in next(iter(json.loads((tmp_path / 'b.json').read_text(encoding='utf-8'))['skipped']))
