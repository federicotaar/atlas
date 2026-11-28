"""Cartelle autorizzate e browser locale (Playwright simulato)."""
import os

import pytest

from app.connectors import ConnectorError, get_connector
from app.connectors import browser as browser_mod
from tests.test_connectors import FakeHttp

F = get_connector("folders")
B = get_connector("browser")


def _env(root):
    return {"ATLAS_GRANTED_FOLDERS": str(root)}


def test_folders_off_without_grant():
    assert not F.configured({})
    with pytest.raises(ConnectorError, match="ATLAS_GRANTED_FOLDERS"):
        F.call("list", {"path": "/tmp"}, env={}, http=FakeHttp({}))


def test_folders_read_list_write_inside_grant(tmp_path):
    env = _env(tmp_path)
    (tmp_path / "a.txt").write_text("ciao")
    assert F.call("list", {"path": str(tmp_path)}, env=env)[0]["nome"] == "a.txt"
    assert F.call("read", {"path": str(tmp_path / "a.txt")}, env=env)["testo"] == "ciao"
    with pytest.raises(ConnectorError, match="connector_write"):
        F.call("write", {"path": str(tmp_path / "b.txt"), "text": "x"}, env=env)
    assert not (tmp_path / "b.txt").exists()
    out = F.call("write", {"path": str(tmp_path / "b.txt"), "text": "x"}, env=env, allow_write=True)
    assert (tmp_path / "b.txt").read_text() == "x" and not out["sovrascritto"]


def test_folders_block_escapes_and_secrets(tmp_path):
    root = tmp_path / "grant"
    root.mkdir()
    outside = tmp_path / "segreto.txt"
    outside.write_text("no")
    env = _env(root)
    (root / ".env").write_text("TOKEN=1")
    (root / "id_rsa").write_text("k")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("c")
    link = root / "ln"
    os.symlink(outside, link)
    for bad in (str(outside), str(root / ".." / "segreto.txt"), str(link), str(root / ".env"),
                str(root / "id_rsa"), str(root / ".git" / "config"), "relativo.txt"):
        with pytest.raises(ConnectorError):
            F.call("read", {"path": bad}, env=env)
    with pytest.raises(ConnectorError):
        F.call("write", {"path": str(root / ".env"), "text": "x"}, env=env, allow_write=True)
    names = [e["nome"] for e in F.call("list", {"path": str(root)}, env=env)]
    assert not {".env", ".git", "id_rsa"} & set(names)


def test_folders_binary_and_truncation(tmp_path):
    env = _env(tmp_path)
    (tmp_path / "x.bin").write_bytes(b"\x00\x01" * 10)
    with pytest.raises(ConnectorError, match="binario"):
        F.call("read", {"path": str(tmp_path / "x.bin")}, env=env)
    (tmp_path / "big.txt").write_text("a" * 150_000)
    out = F.call("read", {"path": str(tmp_path / "big.txt")}, env=env)
    assert out["troncato"] and len(out["testo"]) == 100_000


def test_browser_is_read_only_and_validates_urls(monkeypatch):
    monkeypatch.setattr(browser_mod, "_url_ok", lambda u: "rete locale" if "127.0.0.1" in u else None)
    calls = []

    def fake(url):
        calls.append(url)
        return {"url": url, "titolo": "T", "testo": "x" * 30_000, "link": [{"testo": "a", "url": "u"}]}
    monkeypatch.setattr(browser_mod, "_RUNNER", fake)
    env = {"ATLAS_BROWSER": "1"}
    out = B.call("page_text", {"url": "https://example.org"}, env=env)
    assert out["titolo"] == "T" and len(out["testo"]) == 20_000
    assert B.call("page_links", {"url": "https://example.org"}, env=env)["link"][0]["url"] == "u"
    with pytest.raises(ConnectorError, match="non consentito"):
        B.call("page_text", {"url": "http://127.0.0.1:8000"}, env=env)
    assert calls == ["https://example.org", "https://example.org"]
    assert not any(a.write for a in B.actions.values())
    monkeypatch.setattr(browser_mod, "_RUNNER",
                        lambda u: {"url": "http://127.0.0.1/x", "testo": "", "link": []})
    with pytest.raises(ConnectorError, match="reindirizzato"):
        B.call("page_text", {"url": "https://example.org"}, env=env)
    assert not B.configured({})
