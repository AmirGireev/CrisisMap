# Prüft Genauigkeit der Koordinaten und das Speichern von Ergebnissen in der Datenbank.
import pytest

from tests.conftest import make_event


def test_koordinaten_bleiben_genau(tmp_db):
    tmp_db.upsert([make_event('a', 'fire', lat=39.81234, lon=-8.01234), make_event('b', 'storm', minor=True)])
    ev = tmp_db.list_events()
    assert [e['id'] for e in ev] == ['a']
    assert ev[0]['lat'] == pytest.approx(39.81234, abs=1e-9)
    assert {e['id'] for e in tmp_db.list_events(minor=True)} == {'a', 'b'}
    assert tmp_db.get_event('b')['minor'] == 1 and tmp_db.get_event('nope') is None


def test_ergebnisse(tmp_db):
    assert tmp_db.load_result('x') is None
    tmp_db.save_result('x', {'a': [1, 2]})
    tmp_db.save_result('x', {'a': [3]})
    ts, data = tmp_db.load_result('x')
    assert data == {'a': [3]} and ts.tzinfo is not None
