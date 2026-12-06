# Prüft die Datenbank-Funktionen gegen ein echtes Postgres (nur wenn TEST_DATABASE_URL gesetzt ist, sonst übersprungen).
import os
from datetime import timedelta

import pytest

from app import db
from tests.conftest import make_event

URL = os.environ.get('TEST_DATABASE_URL')
pytestmark = pytest.mark.skipif(not URL, reason='TEST_DATABASE_URL fehlt')


@pytest.fixture
def pg(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', URL)
    db.close_pool()
    db.init()
    with db.session() as c:
        c.execute('DELETE FROM events')
        c.execute('DELETE FROM results')
    yield db
    db.close_pool()


def test_speichern_und_lesen(pg):
    pg.upsert([make_event('a', 'fire', lat=39.81234, lon=-8.01234), make_event('b', 'storm', minor=True)])
    ev = pg.list_events()
    assert [e['id'] for e in ev] == ['a']
    assert ev[0]['lat'] == pytest.approx(39.81234, abs=1e-9)
    assert {e['id'] for e in pg.list_events(minor=True)} == {'a', 'b'}
    assert pg.get_event('b')['minor'] == 1 and pg.get_event('nope') is None


def test_neu_gesehen_macht_wieder_aktiv(pg):
    pg.upsert([make_event('a', 'storm')])
    assert pg.sync_source('test', []) == 1
    assert pg.list_events() == [] and [e['id'] for e in pg.list_ended()] == ['a']
    pg.upsert([make_event('a', 'storm', severity=7.0)])
    assert [e['severity'] for e in pg.list_events()] == [7.0] and pg.list_ended() == []


def test_beenden_behalten_und_aufraeumen(pg):
    pg.upsert([make_event('a', 'storm'), make_event('b', 'storm'), make_event('c', 'storm')])
    assert pg.sync_source('test', ['a']) == 2
    assert [e['id'] for e in pg.list_events()] == ['a']
    old = db.iso(db.now() - timedelta(days=db.KEEP_DAYS + 1))
    with pg.session() as c:
        c.execute("UPDATE events SET ts=?, ended_ts=? WHERE id='b'", (old, old))
    assert pg.purge_expired() == 1
    assert {e['id'] for e in pg.list_ended()} == {'c'}


def test_ergebnisse(pg):
    assert pg.load_result('x') is None
    pg.save_result('x', {'a': [1, 2]})
    pg.save_result('x', {'a': [3]})
    ts, data = pg.load_result('x')
    assert data == {'a': [3]} and ts.tzinfo is not None
