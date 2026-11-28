"""Desktop integration dello stage 9: mount sotto /agent, lock istanza
singola e provisioning provider/chiavi dalla superficie web."""
from __future__ import annotations

import os
import stat

import pytest

from app.webui import AgentAlreadyRunning, AgentLock, ConfigAPI, create_app

from .test_webui import make_session


class FakeSpec:
    type = "fake"
    requires_key = True
    api_key_env = "ATLAS_TEST_KEY"


class FakeSpecDisabled:
    type = "fake"
    requires_key = True
    api_key_env = "ATLAS_TEST_KEY2"
    enabled = False


class FakeRegistryForConfig:
    def __init__(self):
        self._order = ["fake", "cloud"]
        self._enabled_overrides = {}
        self._model_overrides = {}

    def spec(self, name):
        if name == "fake":
            return FakeSpec()
        if name == "cloud":
            return FakeSpecDisabled()
        raise KeyError(name)

    def set_enabled(self, name, enabled=True):
        self.spec(name)
        self._enabled_overrides[name] = enabled

    def usable(self, name):
        spec = self.spec(name)
        if not self._enabled_overrides.get(name, getattr(spec, "enabled", True)):
            return False, "disabilitato in config"
        if os.environ.get(spec.api_key_env):
            return True, ""
        return False, f"chiave mancante ({spec.api_key_env} non impostata)"

    def set_model(self, name, model):
        self.spec(name)
        self._model_overrides[name] = model

    def current_model(self, name):
        return self._model_overrides.get(name, "fake-1")


def make_config(tmp_path):
    state = {"active": "fake"}
    return ConfigAPI(FakeRegistryForConfig(), tmp_path,
                     lambda: state["active"],
                     lambda n: state.__setitem__("active", n)), state


def test_page_and_api_work_mounted_under_prefix(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    session, _store = make_session(tmp_path, [])
    config, _state = make_config(tmp_path)
    parent = FastAPI()
    parent.mount("/agent", create_app(session, config))
    client = TestClient(parent)

    page = client.get("/agent/")
    assert page.status_code == 200 and "Instinctt" in page.text
    # URL relativi: il montaggio sotto /agent non rompe le chiamate API
    assert "fetch('api/state')" in page.text
    assert "fetch('/api/state')" not in page.text

    assert client.get("/agent/api/state").status_code == 200
    info = client.get("/agent/api/config").json()
    assert info["active"] == "fake"
    assert info["providers"][0]["key_set"] is False


def test_config_set_provider_writes_key_without_echo(tmp_path, monkeypatch):
    monkeypatch.delenv("ATLAS_TEST_KEY", raising=False)
    session, _store = make_session(tmp_path, [])
    config, state = make_config(tmp_path)
    from fastapi.testclient import TestClient
    client = TestClient(create_app(session, config))

    resp = client.post("/api/config/provider",
                       json={"name": "fake", "api_key": "sk-live-abcdefgh"})
    body = resp.json()
    assert body == {"ok": True, "active": "fake"}
    assert "sk-live-abcdefgh" not in resp.text  # mai in risposta
    assert state["active"] == "fake"
    env_path = tmp_path / ".env"
    assert "ATLAS_TEST_KEY=sk-live-abcdefgh" in env_path.read_text()
    assert stat.S_IMODE(env_path.stat().st_mode) == 0o600
    assert os.environ["ATLAS_TEST_KEY"] == "sk-live-abcdefgh"
    # info riporta solo key_set, mai il valore
    info = client.get("/api/config").json()
    assert info["providers"][0]["key_set"] is True
    assert "sk-live" not in client.get("/api/config").text
    # aggiornamento: una sola riga, valore nuovo
    client.post("/api/config/provider",
                json={"name": "fake", "api_key": "sk-live-nuova123"})
    lines = [line for line in env_path.read_text().splitlines()
             if line.startswith("ATLAS_TEST_KEY=")]
    assert lines == ["ATLAS_TEST_KEY=sk-live-nuova123"]


def test_config_rejects_unknown_and_unusable(tmp_path, monkeypatch):
    monkeypatch.delenv("ATLAS_TEST_KEY", raising=False)
    config, _state = make_config(tmp_path)
    assert config.set_provider("inesistente")["ok"] is False
    result = config.set_provider("fake")  # senza chiave: non usabile
    assert result["ok"] is False and "chiave mancante" in result["error"]


def test_agent_lock_contention_and_release(tmp_path):
    first = AgentLock(tmp_path)
    first.acquire()
    assert (tmp_path / "agent.lock").read_text() == str(os.getpid())
    with pytest.raises(AgentAlreadyRunning):
        AgentLock(tmp_path).acquire()
    first.release()
    assert not (tmp_path / "agent.lock").exists()
    second = AgentLock(tmp_path)  # dopo il rilascio si riprende
    second.acquire()
    second.release()


def test_agent_lock_recycles_stale_pid(tmp_path):
    dead_pid = 2 ** 22
    while True:  # trova un PID sicuramente morto
        try:
            os.kill(dead_pid, 0)
            dead_pid += 1
        except (ProcessLookupError, PermissionError):
            break
    (tmp_path / "agent.lock").write_text(str(dead_pid))
    lock = AgentLock(tmp_path)
    lock.acquire()  # lock stale riciclato senza errore
    assert (tmp_path / "agent.lock").read_text() == str(os.getpid())
    lock.release()


def test_provider_choice_persisted(tmp_path, monkeypatch):
    """Il provider scelto finisce in .env (ATLAS_PROVIDER) e sopravvive
    a un nuovo ConfigAPI (simula riavvio), senza mai esporre la chiave."""
    monkeypatch.delenv("ATLAS_TEST_KEY", raising=False)
    monkeypatch.delenv("ATLAS_PROVIDER", raising=False)
    config, state = make_config(tmp_path)
    config.set_provider("fake", "sk-live-abcdefgh")
    text = (tmp_path / ".env").read_text()
    assert "ATLAS_PROVIDER=fake" in text
    assert os.environ["ATLAS_PROVIDER"] == "fake"
    # riavvio: il .env e' la fonte
    monkeypatch.delenv("ATLAS_PROVIDER", raising=False)
    from app.providers.registry import load_dotenv
    load_dotenv(tmp_path / ".env")
    assert os.environ.get("ATLAS_PROVIDER") == "fake"
    assert os.environ.get("ATLAS_TEST_KEY") == "sk-live-abcdefgh"


def test_enable_disabled_provider_with_key(tmp_path, monkeypatch):
    """Un provider disabilitato nel YAML si attiva dalla pagina quando si
    salva la chiave: override runtime + persistenza, YAML mai toccato."""
    monkeypatch.delenv("ATLAS_TEST_KEY2", raising=False)
    config, state = make_config(tmp_path)
    refused = config.set_provider("cloud")  # senza chiave resta disabilitato
    assert refused["ok"] is False and "disabilitato" in refused["error"]
    ok = config.set_provider("cloud", "sk-cloud-xyz123")
    assert ok == {"ok": True, "active": "cloud"}
    env_text = (tmp_path / ".env").read_text()
    assert "ATLAS_ENABLED_PROVIDERS=cloud" in env_text
    assert "ATLAS_PROVIDER=cloud" in env_text
    assert "sk-cloud-xyz123" not in config.info().__repr__()


def test_page_escapes_model_html_and_renders_markdown(tmp_path):
    """La pagina fa SEMPRE escape dell'HTML del modello e applica solo
   **grassetto** e `codice` generati da lei: niente HTML grezzo."""
    session, _store = make_session(tmp_path, [])
    from fastapi.testclient import TestClient
    page = TestClient(create_app(session)).get("/").text
    assert "function esc(s)" in page and "function md(s)" in page
    assert "d.innerHTML = md(text)" in page
    assert "d.textContent = text" not in page
    assert "<strong>" not in page.split("function md")[0]  # niente markup atteso nel chrome


def test_config_set_model_persisted(tmp_path, monkeypatch):
    """Il modello custom scelto dalla pagina finisce in .env (ATLAS_MODELS),
    sopravvive a un nuovo ConfigAPI (simula riavvio) e si riapplica al
    registry. Rifiuti: modello vuoto, con separatori, provider ignoto."""
    monkeypatch.delenv("ATLAS_MODELS", raising=False)
    config, _state = make_config(tmp_path)
    assert config.set_model("fake", "")["ok"] is False
    assert config.set_model("fake", "a=b")["ok"] is False
    assert config.set_model("inesistente", "x:1b")["ok"] is False
    ok = config.set_model("fake", "qwen3.8:27b")
    assert ok["ok"] is True and ok["model"] == "qwen3.8:27b"
    assert config._registry.current_model("fake") == "qwen3.8:27b"
    assert "ATLAS_MODELS=fake=qwen3.8:27b" in (tmp_path / ".env").read_text()
    # merge con un secondo provider: nessuna riga persa
    config.set_model("cloud", "model-b:2b")
    value = os.environ["ATLAS_MODELS"]
    assert "fake=qwen3.8:27b" in value and "cloud=model-b:2b" in value
    # riavvio: il .env e' la fonte, il reapply del boot la ripristina
    monkeypatch.delenv("ATLAS_MODELS", raising=False)
    from app.providers.registry import load_dotenv
    load_dotenv(tmp_path / ".env")
    config2, _ = make_config(tmp_path)
    for pair in os.environ["ATLAS_MODELS"].split(","):
        n, m = pair.split("=", 1)
        config2._registry.set_model(n, m)
    assert config2._registry.current_model("fake") == "qwen3.8:27b"
    assert config2._registry.current_model("cloud") == "model-b:2b"


def test_config_model_endpoint(tmp_path, monkeypatch):
    """L'endpoint /api/config/model instrada la stessa persistenza."""
    monkeypatch.delenv("ATLAS_MODELS", raising=False)
    from fastapi.testclient import TestClient

    session, _store = make_session(tmp_path, [])
    config, _state = make_config(tmp_path)
    client = TestClient(create_app(session, config))
    resp = client.post("/api/config/model",
                       json={"name": "fake", "model": "llama3.2:3b"})
    assert resp.json()["ok"] is True
    assert "ATLAS_MODELS=fake=llama3.2:3b" in (tmp_path / ".env").read_text()
    assert client.post("/api/config/model",
                       json={"name": "fake", "model": ""}).json()["ok"] is False
