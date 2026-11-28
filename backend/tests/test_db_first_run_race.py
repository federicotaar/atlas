"""Prima partenza: piu' thread che chiamano get_engine non devono far collidere create_all."""
import threading

from app import db


def test_concurrent_first_get_engine(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_DATABASE_URL", f"sqlite:///{tmp_path}/race.db")
    from app.config import get_settings
    get_settings.cache_clear()
    db.get_engine.cache_clear()
    errors, engines = [], []
    barrier = threading.Barrier(6)

    def work():
        try:
            barrier.wait()
            engines.append(db.get_engine())
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    db.get_engine.cache_clear()
    get_settings.cache_clear()
    assert errors == [] and len({id(e) for e in engines}) == 1
