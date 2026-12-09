# Prüft die zwei Tempo-Faktoren: Datei lesen, ohne Datei neutral, wahrscheinliche Zone kleiner und mögliche größer.
import json

import pytest

from app.models import fire_spread, zone_scale
from app.models.clusters import fire_clusters

WINDS = [(12.0, 270.0)] * 12


def _cluster(n=1):
    return fire_clusters([{'lat': 39.8, 'lon': -8.0 + i * 0.001, 'severity': 1, 'ts': None} for i in range(n)])[0]


def test_ohne_datei_gleich_eins(monkeypatch):
    monkeypatch.setattr(zone_scale, 'SCALES', None)
    assert zone_scale.scales() == (1.0, 1.0)


def test_datei_lesen(tmp_path):
    f = tmp_path / 'z.json'
    f.write_text(json.dumps({'likely': 1.0, 'possible': 3.9}))
    assert zone_scale.scales(zone_scale.load(str(f))) == (1.0, 3.9)


@pytest.mark.parametrize('raw', ['kaputt', '{"likely":1}', '{"likely":0,"possible":2}', '{"likely":1,"possible":99}'])
def test_falsche_datei_wird_ignoriert(tmp_path, raw):
    f = tmp_path / 'z.json'
    f.write_text(raw)
    assert zone_scale.load(str(f)) is None
    assert zone_scale.load(str(tmp_path / 'fehlt.json')) is None


def test_wahrscheinlich_kleiner_moeglich_groesser(monkeypatch):
    monkeypatch.setattr(zone_scale, 'SCALES', {'likely': 0.5, 'possible': 3.0})
    cl = _cluster()
    core, possible, _ = fire_spread.zones(cl, WINDS, 12)
    old_core, old_possible, _ = fire_spread.band(cl, WINDS, 12)
    assert core.area < old_core.area
    assert possible.area > old_possible.area
    assert possible.contains(core)


def test_stunde_null_unveraendert(monkeypatch):
    monkeypatch.setattr(zone_scale, 'SCALES', {'likely': 0.5, 'possible': 3.0})
    cl = _cluster()
    assert fire_spread.zones(cl, WINDS, 0)[0].equals(cl['hull'])
