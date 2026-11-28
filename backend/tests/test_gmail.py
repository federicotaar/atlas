"""Gmail (leggi + bozze, mai invio): risposte simulate, nessun account reale."""
import base64
import email
import json
from pathlib import Path

import pytest

from app.connectors import ConnectorError, get_connector
from tests.test_connectors import FakeHttp

G = get_connector("google")
ENV = {"ATLAS_GOOGLE_TOKEN": "ya29.s"}


def _b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_gmail_search_returns_metadata():
    http = FakeHttp({
        "/messages/m1111111?": (200, {"snippet": "ciao", "payload": {"headers": [
            {"name": "From", "value": "Prof <prof@scuola.it>"}, {"name": "Subject", "value": "Verifica"},
            {"name": "Date", "value": "Mon"}]}}),
        "/messages?": (200, {"messages": [{"id": "m1111111"}]})})
    out = G.call("gmail_search", {"query": "from:prof is:unread", "limit": 3}, env=ENV, http=http)
    assert out == [{"id": "m1111111", "da": "Prof <prof@scuola.it>", "oggetto": "Verifica",
                    "data": "Mon", "anteprima": "ciao"}]
    assert "maxResults=3" in http.calls[0][1] and "q=from%3Aprof%20is%3Aunread" in http.calls[0][1]
    assert all(m == "GET" for m, *_ in http.calls)


def test_gmail_read_decodes_plain_text_and_flags_untrusted():
    payload = {"headers": [{"name": "Subject", "value": "Hey"}], "mimeType": "multipart/alternative",
               "parts": [{"mimeType": "text/plain", "body": {"data": _b64("Testo della mail")}},
                         {"mimeType": "text/html", "body": {"data": _b64("<b>x</b>")}}]}
    http = FakeHttp({"/messages/abc12345?": (200, {"payload": payload})})
    out = G.call("gmail_read", {"message_id": "abc12345"}, env=ENV, http=http)
    assert out["testo"] == "Testo della mail" and "non verificato" in out["nota"]
    with pytest.raises(ConnectorError):
        G.call("gmail_read", {"message_id": "../../x"}, env=ENV, http=http)


def test_gmail_draft_needs_write_permission_and_never_sends():
    http = FakeHttp({"/drafts": (200, {"id": "r-1"})})
    args = {"to": "amico@example.com", "subject": "Ciao", "body": "Ci vediamo domani"}
    with pytest.raises(ConnectorError, match="connector_write"):
        G.call("gmail_draft", args, env=ENV, http=http)
    assert not http.calls
    out = G.call("gmail_draft", args, env=ENV, http=http, allow_write=True)
    assert out["bozza_creata"] and "NON inviata" in out["nota"]
    method, url, _, body = http.calls[0]
    assert method == "POST" and url.endswith("/users/me/drafts")
    raw = body["message"]["raw"]
    msg = email.message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    assert msg["To"] == "amico@example.com" and msg["Subject"] == "Ciao"
    assert "Ci vediamo domani" in msg.get_payload(decode=True).decode()


def test_gmail_draft_rejects_header_injection():
    http = FakeHttp({"/drafts": (200, {"id": "r"})})
    for bad in ({"to": "a@b.it\nBcc: x@y.it", "subject": "s", "body": "b"},
                {"to": "a@b.it, c@d.it", "subject": "s", "body": "b"},
                {"to": "a@b.it", "subject": "s\nBcc: x@y.it", "body": "b"},
                {"to": "non-un-indirizzo", "subject": "s", "body": "b"}):
        with pytest.raises(ConnectorError):
            G.call("gmail_draft", bad, env=ENV, http=http, allow_write=True)
    assert not http.calls


def test_no_send_anywhere_in_connector_source():
    src = (Path(__file__).resolve().parents[1] / "app" / "connectors" / "google.py").read_text()
    assert "/send" not in src and "messages/send" not in src and "drafts/send" not in src
    assert not any(n.endswith("send") for n in G.actions)
    assert json.dumps(sorted(G.actions)).count("gmail") == 3
