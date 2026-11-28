"""Webcam (un fotogramma, confermato, locale) e Gmail (leggi + bozze, mai invio): simulati."""
import base64
import email
import json
from pathlib import Path

import pytest

from app.agent import commands as cmds
from app.agent import controls as c
from app.agent import tools as agent_tools
from app.agent import vision as vz
from app.agent.permissions import Decision, Mode, decide
from app.connectors import ConnectorError, get_connector
from tests.test_admin_vision_sandbox import PNG, Post, ctx
from tests.test_connectors import FakeHttp

JPG = b"\xff\xd8\xff" + b"0" * 32


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setenv("ATLAS_ADMIN_DIR", str(tmp_path / "adm"))
    c.CONTROLS.__init__()
    yield
    c.CONTROLS.__init__()


# --- webcam ---------------------------------------------------------------------

def test_camera_off_by_default_denied_in_every_mode(tmp_path):
    for mode in Mode:
        assert decide(mode, "camera_look", {}, tmp_path)[0] is Decision.DENY


def test_camera_always_asks_even_in_yolo(tmp_path):
    c.CONTROLS.camera = True
    for mode in Mode:
        d, why = decide(mode, "camera_look", {}, tmp_path)
        assert d is Decision.ASK and "webcam" in why


def test_camera_toggle_local_only():
    lines = []

    def cc(ch):
        return cmds.CommandContext(registry=None, state={}, store=None, out=lines.append,
                                   get_active=lambda: "x", set_active=lambda n: None,
                                   describe_registry=lambda *a: None, channel=ch)
    cmds.handle_command("/vision camera on", cc("telegram"))
    assert not c.CONTROLS.camera and "solo dalla CLI" in lines[-1]
    cmds.handle_command("/vision camera on", cc("webui"))
    assert c.CONTROLS.camera and "UN fotogramma" in lines[-1] and "Mai in background" in lines[-1]
    cmds.handle_command("/vision camera off", cc("whatsapp"))
    assert not c.CONTROLS.camera


def test_capture_camera_tries_tools_and_overwrites_single_file(tmp_path):
    calls = []

    def runner(argv):
        calls.append(argv[0])
        if argv[0] == "fswebcam":
            Path(argv[-1]).write_bytes(JPG)
            return 0
        return 1
    out = vz.capture_camera(tmp_path, runner=runner,
                            which=lambda e: "/x/" + e if e in ("imagesnap", "fswebcam") else None)
    assert calls == ["imagesnap", "fswebcam"] and out.name == "webcam-ultimo.jpg"
    with pytest.raises(vz.VisionError, match="webcam"):
        vz.capture_camera(tmp_path, runner=runner, which=lambda e: None)


def _wire(monkeypatch, shots):
    def fake(dest):
        dest.mkdir(parents=True, exist_ok=True)
        f = dest / "webcam-ultimo.jpg"
        f.write_bytes(PNG)
        shots.append(f)
        return f
    monkeypatch.setattr(vz, "capture_camera", fake)
    monkeypatch.setattr(agent_tools, "_VISION_POST",
                        Post({"/api/chat": (200, {"message": {"content": "una persona alla scrivania"}})}))
    monkeypatch.setenv("ATLAS_VISION_CLOUD", "0")


def test_camera_tool_off_takes_nothing(monkeypatch, tmp_path):
    shots = []
    _wire(monkeypatch, shots)
    assert "spenta" in agent_tools.CAMERA_LOOK.run({}, ctx(tmp_path))
    assert not shots


def test_camera_tool_local_and_frame_not_kept(monkeypatch, tmp_path):
    shots = []
    _wire(monkeypatch, shots)
    c.CONTROLS.camera = True
    out = agent_tools.CAMERA_LOOK.run({"question": "chi c'e'?"}, ctx(tmp_path))
    assert "una persona alla scrivania" in out and "in locale" in out and "non salvato" in out
    assert not shots[0].exists()                                  # cancellato dopo l'uso
    assert not list((tmp_path / "data" / "vision").glob("webcam-2*"))


def test_camera_tool_keeps_only_when_asked(monkeypatch, tmp_path):
    shots = []
    _wire(monkeypatch, shots)
    c.CONTROLS.camera = True
    out = agent_tools.CAMERA_LOOK.run({"keep": True}, ctx(tmp_path))
    assert "salvato su richiesta di Fred" in out
    assert len(list((tmp_path / "data" / "vision").glob("webcam-2*.jpg"))) == 1


def test_camera_tool_registered():
    assert "camera_look" in agent_tools.TOOLS_BY_NAME
    assert not agent_tools.TOOLS_BY_NAME["camera_look"].read_only


# --- Gmail ------------------------------------------------------------------------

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
