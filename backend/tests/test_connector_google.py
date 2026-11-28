"""Connettore Google con risposte simulate (nessun account reale)."""
import pytest

from app.connectors import ConnectorError, get_connector
from tests.test_connectors import FakeHttp

ENV = {"ATLAS_GOOGLE_TOKEN": "ya29.s"}
G = get_connector("google")


def test_calendar_list_and_bearer():
    http = FakeHttp({"/calendar/v3/": (200, {"items": [
        {"id": "e1", "summary": "Verifica", "start": {"dateTime": "2026-12-01T09:00:00+01:00"},
         "end": {"dateTime": "2026-12-01T10:00:00+01:00"}}]})})
    out = G.call("calendar_list", {"limit": 5}, env=ENV, http=http)
    assert out[0]["titolo"] == "Verifica"
    m, url, h, _ = http.calls[0]
    assert m == "GET" and "maxResults=5" in url and h["Authorization"] == "Bearer ya29.s"


def test_calendar_create_is_write_only_and_validates():
    http = FakeHttp({"/events": (200, {"id": "n1", "htmlLink": "https://cal/x"})})
    args = {"summary": "Studio", "start": "2026-12-02T15:00:00+01:00",
            "end": "2026-12-02T16:00:00+01:00"}
    with pytest.raises(ConnectorError, match="connector_write"):
        G.call("calendar_create", args, env=ENV, http=http)
    assert not http.calls
    out = G.call("calendar_create", args, env=ENV, http=http, allow_write=True)
    assert out["creato"] and http.calls[0][0] == "POST"
    assert http.calls[0][3]["start"] == {"dateTime": "2026-12-02T15:00:00+01:00"}
    with pytest.raises(ConnectorError):
        G.call("calendar_create", {**args, "start": "domani"}, env=ENV, http=http, allow_write=True)


def test_drive_search_escapes_quotes():
    http = FakeHttp({"/drive/v3/files": (200, {"files": [{"id": "f1", "name": "Appunti"}]})})
    out = G.call("drive_search", {"query": "a' or '1'='1"}, env=ENV, http=http)
    assert out[0]["nome"] == "Appunti"
    assert "%27%20or%20%271%27%3D%271" not in http.calls[0][1]


def test_docs_and_sheets_read_and_id_validation():
    http = FakeHttp({"/documents/": (200, {"title": "T", "body": {"content": [
        {"paragraph": {"elements": [{"textRun": {"content": "ciao "}},
                                    {"textRun": {"content": "mondo"}}]}}]}}),
                     "/spreadsheets/": (200, {"range": "A1:B2", "values": [["a", "b"]]})})
    assert G.call("docs_read", {"doc_id": "abcde12345"}, env=ENV, http=http)["testo"] == "ciao mondo"
    assert G.call("sheets_read", {"sheet_id": "abcde12345", "range": "Foglio1!A1:B2"},
                  env=ENV, http=http)["righe"] == [["a", "b"]]
    with pytest.raises(ConnectorError):
        G.call("docs_read", {"doc_id": "../x"}, env=ENV, http=http)


def test_tasks_and_classroom():
    http = FakeHttp({"/tasks/v1/": (200, {"items": [{"id": "t1", "title": "Studiare"}]}),
                     "/courses?": (200, {"courses": [{"id": "9", "name": "Informatica"}]}),
                     "/courseWork": (200, {"courseWork": [{"id": "w", "title": "Esercizi"}]})})
    assert G.call("tasks_list", {}, env=ENV, http=http)[0]["titolo"] == "Studiare"
    assert G.call("classroom_courses", {}, env=ENV, http=http)[0]["nome"] == "Informatica"
    assert G.call("classroom_coursework", {"course_id": "9"}, env=ENV, http=http)[0]["titolo"] == "Esercizi"
    out = G.call("tasks_add", {"title": "x", "due": "2026-12-05"}, env=ENV,
                 http=FakeHttp({"/tasks/v1/": (200, {"id": "n"})}), allow_write=True)
    assert out["creato"]


def test_refresh_token_flow():
    env = {"ATLAS_GOOGLE_CLIENT_ID": "cid", "ATLAS_GOOGLE_CLIENT_SECRET": "sec",
           "ATLAS_GOOGLE_REFRESH_TOKEN": "rt"}
    http = FakeHttp({"oauth2.googleapis.com/token": (200, {"access_token": "fresh"}),
                     "/tasks/v1/": (200, {"items": []})})
    assert G.configured(env)
    G.call("tasks_list", {}, env=env, http=http)
    assert "refresh_token=rt" in http.calls[0][3]
    assert http.calls[1][2]["Authorization"] == "Bearer fresh"
    bad = FakeHttp({"oauth2.googleapis.com/token": (400, {"error": "invalid_grant"})})
    with pytest.raises(ConnectorError, match="7 giorni"):
        G.call("tasks_list", {}, env=env, http=bad)


def test_not_configured():
    assert not G.configured({})
    with pytest.raises(ConnectorError, match="ATLAS_GOOGLE_TOKEN"):
        G.call("tasks_list", {}, env={}, http=FakeHttp({}))
