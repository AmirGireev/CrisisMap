# Startet den Datenabruf im Hintergrund, es läuft immer nur einer gleichzeitig.
import threading

from app.ingest import run as ingest_run

_lock = threading.Lock()


def _job():
    try:
        ingest_run.run()
    except Exception as e:
        print('Abruf fehlgeschlagen -', type(e).__name__, e)
    finally:
        _lock.release()


def start():
    # Nur einer gleichzeitig
    if not _lock.acquire(blocking=False):
        return False
    threading.Thread(target=_job, daemon=True).start()
    return True
