"""Discord, Spotify, Dropbox con risposte simulate."""
import pytest

from app.connectors import ConnectorError, get_connector
from tests.test_connectors import ENV, FakeHttp


def test_discord_read_and_post():
    d = get_connector("discord")
    http = FakeHttp({"/messages": (200, [{"author": {"username": "a"}, "content": "ciao"}]),
                     "/guilds/": (200, [{"id": "1", "name": "gen", "type": 0}])})
    assert d.call("read_messages", {"channel_id": "12345678"}, env=ENV, http=http)[0]["testo"] == "ciao"
    assert http.calls[0][2]["Authorization"] == "Bot d_s"
    assert d.call("list_channels", {"guild_id": "12345678"}, env=ENV, http=http)[0]["nome"] == "gen"
    with pytest.raises(ConnectorError):
        d.call("read_messages", {"channel_id": "1/../x"}, env=ENV, http=http)
    with pytest.raises(ConnectorError, match="connector_write"):
        d.call("post_message", {"channel_id": "12345678", "text": "x"}, env=ENV, http=http)
    out = d.call("post_message", {"channel_id": "12345678", "text": "x"}, env=ENV,
                 http=FakeHttp({"/messages": (200, {"id": "9"})}), allow_write=True)
    assert out["inviato"]


def test_spotify():
    s = get_connector("spotify")
    http = FakeHttp({"currently-playing": (200, {"is_playing": True, "item": {
        "name": "Brano", "artists": [{"name": "Tizio"}]}})})
    assert s.call("now_playing", {}, env=ENV, http=http)["brano"] == "Brano"
    idle = FakeHttp({"currently-playing": (204, None)})
    assert s.call("now_playing", {}, env=ENV, http=idle) == {"in_riproduzione": False}
    top = FakeHttp({"/top/tracks": (200, {"items": [{"name": "T", "artists": []}]})})
    assert s.call("top_tracks", {}, env=ENV, http=top)[0]["brano"] == "T"
    with pytest.raises(ConnectorError, match="Premium"):
        s.call("pause", {}, env=ENV, http=FakeHttp({"/pause": (403, {})}), allow_write=True)


def test_dropbox():
    d = get_connector("dropbox")
    http = FakeHttp({"list_folder": (200, {"entries": [
        {".tag": "file", "name": "a.pdf", "path_display": "/Scuola/a.pdf"}]}),
        "search_v2": (200, {"matches": [{"metadata": {"metadata": {"name": "b", "path_display": "/b"}}}]}),
        "create_folder": (200, {})})
    assert d.call("list_folder", {"path": "/Scuola"}, env=ENV, http=http)[0]["nome"] == "a.pdf"
    assert d.call("search", {"query": "b"}, env=ENV, http=http)[0]["percorso"] == "/b"
    for bad in ("Scuola", "/a/../b"):
        with pytest.raises(ConnectorError):
            d.call("list_folder", {"path": bad}, env=ENV, http=http)
    assert d.call("create_folder", {"path": "/Nuova"}, env=ENV, http=http, allow_write=True)["creata"]
