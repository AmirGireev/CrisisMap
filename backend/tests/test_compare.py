# Prüft den Modell-Vergleich mit drei künstlichen Bränden, die Auswahl der Beispiel-Brände und die Einstellungen für den Download der großen Brände.
import json

from shapely.geometry import box, mapping

from app.validation import compare_models, metrics, prepare_benchmark as pb, prepare_large, prepare_validation


def _fire(i):
    lon = -8.0 + i * 0.3
    return {'id': f'x{i}', 'hours': 6, 'winds': {'best_match': [[12, 270]] * 16},
            'hotspots': [{'lat': 39.8, 'lon': lon, 'severity': 1.0}, {'lat': 39.801, 'lon': lon + 0.001, 'severity': 1.0}],
            'real': mapping(box(lon - 0.02, 39.78, lon + 0.03, 39.83)), 'fwi': None}


def test_vergleich_laeuft(tmp_path, capsys):
    f = tmp_path / 'b.json'
    f.write_text(json.dumps({'fires': [_fire(i) for i in range(3)]}))
    compare_models.main(str(f))
    out = capsys.readouterr().out
    assert '3 Brände' in out and 'alt (Grundwerte)' in out and 'jetzt (live)' in out and 'möglich' in out


def test_grosse_brande_einstellungen(monkeypatch):
    monkeypatch.setattr(pb, 'LAYERS', dict(pb.LAYERS))
    monkeypatch.setattr(pb, 'WHERE', pb.WHERE)
    monkeypatch.setattr(pb, 'MODELS', list(pb.MODELS))
    for name in ('LIMIT', 'MAX_HOURS', 'WIND_HOURS'):
        monkeypatch.setattr(pb, name, getattr(pb, name))
    prepare_large.configure()
    assert 2017 not in pb.LAYERS and pb.MAX_HOURS == 36 and pb.WIND_HOURS >= pb.MAX_HOURS
    assert '1000' in pb.WHERE and prepare_large.OUT.endswith('benchmark_large.json')


def _full(i, year=2022, area=5.0):
    return {**_fire(i), 'year': year, 'name': 'Ort, Teil', 'area_km2': area, 't0': '2022-07-10T12:00:00Z',
            'start': '2022-07-10T11:00:00Z'}


def test_beispiel_brand_fall_passt_zum_vertrag():
    from app.schema import ValidationCase
    case = metrics.build_fire_case(_full(0))
    ValidationCase(**case)
    assert case['hours'] == 6 and case['name'].startswith('Ort, Jul 2022')


def test_auswahl_nach_flaeche_ohne_2017():
    fires = [_full(i, year=2017 if i == 0 else 2022, area=float(i + 1)) for i in range(10)]
    picked = prepare_validation.pick(fires)
    assert len(picked) == 3 and all(f['year'] != 2017 for f in picked)
    assert [f['area_km2'] for f in picked] == sorted(f['area_km2'] for f in picked)
