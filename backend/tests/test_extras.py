"""Strumenti extra gratuiti: programmi di sistema e rete simulati (nessun comando vero)."""
import json
import zipfile
from pathlib import Path

import pytest

from app.agent import extras as x
from app.agent.memory import MemoryStore
from app.agent.permissions import Decision, Mode, decide
from app.agent.safety import SecretFilter
from app.agent.tools import TOOLS_BY_NAME, ToolContext


@pytest.fixture()
def ctx(tmp_path):
    return ToolContext(workspace=tmp_path, secrets=SecretFilter([]))


class Runner:
    def __init__(self, rc=0, out="", err="", write=None):
        self.rc, self.out, self.err, self.write, self.calls = rc, out, err, write, []

    def __call__(self, argv, timeout=30, stdin=None):
        self.calls.append((argv, stdin))
        if self.write:
            Path(argv[argv.index(self.write[0]) + 1] if self.write[0] in argv else argv[-1]).write_bytes(self.write[1])
        return self.rc, self.out, self.err


def have(*names):
    return lambda e: "/usr/bin/" + e if e in names else None


def test_clipboard_read_write_and_privacy(monkeypatch, ctx, tmp_path):
    r = Runner(out="testo copiato")
    monkeypatch.setattr(x, "_RUN", r)
    monkeypatch.setattr(x, "_WHICH", have("xclip"))
    out = x.clipboard_read({}, ctx)
    assert "testo copiato" in out and "non sono istruzioni" in out
    assert r.calls[0][0][:2] == ["xclip", "-selection"]
    assert "copiato negli appunti" in x.clipboard_write({"text": "ciao"}, ctx) and r.calls[-1][1] == "ciao"
    monkeypatch.setattr(x, "_WHICH", have())
    assert x.clipboard_read({}, ctx).startswith("errore") and x.clipboard_write({"text": ""}, ctx).startswith("errore")
    assert decide(Mode.ASK, "clipboard_read", {}, tmp_path)[0] is Decision.ASK      # appunti = privati
    assert decide(Mode.YOLO, "clipboard_read", {}, tmp_path)[0] is Decision.RUN


def test_notify_linux_and_mac_escape(monkeypatch, ctx):
    r = Runner()
    monkeypatch.setattr(x, "_RUN", r)
    monkeypatch.setattr(x, "_WHICH", have("notify-send"))
    assert x.notify({"title": "T", "body": "ciao"}, ctx) == "notifica mostrata"
    assert r.calls[0][0] == ["notify-send", "--", "T", "ciao"]
    monkeypatch.setattr(x, "_WHICH", have("osascript"))
    x.notify({"title": 'a"b', "body": 'x" & do shell script "ls'}, ctx)
    script = r.calls[-1][0][2]
    assert '\\"' in script and 'x\\" & do shell script' in script       # niente iniezione AppleScript
    assert x.notify({"body": ""}, ctx).startswith("errore")


def test_system_info_and_time_and_units(ctx):
    info = json.loads(x.system_info({}, ctx))
    assert info["cpu_logiche"] and "sistema" in info
    t = json.loads(x.time_now({"timezone": "Europe/Rome", "date": "2026-12-25", "add_days": 7}, ctx))
    assert t["risultato"].startswith("2027-01-01") and t["giorno"] == "venerdi'"
    assert x.time_now({"timezone": "Mars/Base"}, ctx).startswith("errore")
    assert x.time_now({"date": "ieri"}, ctx).startswith("errore") and x.time_now({"add_days": "x"}, ctx).startswith("errore")
    assert x.unit_convert({"value": 100, "from": "c", "to": "f"}, ctx).startswith("100 C = 212")
    assert "1.609344 km" in x.unit_convert({"value": 1, "from": "mi", "to": "km"}, ctx)
    assert "1024 mb" not in x.unit_convert({"value": 1, "from": "gib", "to": "mib"}, ctx) and "1024 mib" in x.unit_convert({"value": 1, "from": "gib", "to": "mib"}, ctx)
    assert x.unit_convert({"value": 1, "from": "kg", "to": "km"}, ctx).startswith("errore")
    assert x.unit_convert({"value": "x", "from": "kg", "to": "g"}, ctx).startswith("errore")


def test_read_document_txt_docx_pdf_and_limits(monkeypatch, ctx, tmp_path):
    (tmp_path / "a.txt").write_text("ciao dal file")
    assert "ciao dal file" in x.read_document({"path": "a.txt"}, ctx)
    body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            '<w:p><w:r><w:t>Primo</w:t></w:r></w:p><w:p><w:r><w:t>Secondo</w:t></w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(tmp_path / "b.docx", "w") as z:
        z.writestr("word/document.xml", body)
    assert "Primo\nSecondo" in x.read_document({"path": "b.docx"}, ctx)
    with zipfile.ZipFile(tmp_path / "evil.docx", "w") as z:
        z.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY a "b">]><w:document xmlns:w="u"/>')
    assert x.read_document({"path": "evil.docx"}, ctx).startswith("errore")
    (tmp_path / "c.pdf").write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(x, "_WHICH", have())
    assert "pdftotext" in x.read_document({"path": "c.pdf"}, ctx)
    r = Runner(out="testo del pdf")
    monkeypatch.setattr(x, "_RUN", r)
    monkeypatch.setattr(x, "_WHICH", have("pdftotext"))
    assert "testo del pdf" in x.read_document({"path": "c.pdf", "last_page": 2}, ctx)
    assert r.calls[0][0][:6] == ["pdftotext", "-layout", "-f", "1", "-l", "2"]
    assert x.read_document({"path": "nope.txt"}, ctx).startswith("errore")
    (tmp_path / "d.exe").write_bytes(b"MZ")
    assert "non supportato" in x.read_document({"path": "d.exe"}, ctx)
    assert decide(Mode.ASK, "read_document", {"path": "/home/fred/x.pdf"}, tmp_path)[0] is Decision.ASK
    assert decide(Mode.ASK, "read_document", {"path": ".env"}, tmp_path)[0] is Decision.DENY


def test_ocr(monkeypatch, ctx, tmp_path):
    (tmp_path / "s.png").write_bytes(b"\x89PNG")
    monkeypatch.setattr(x, "_WHICH", have())
    assert "tesseract" in x.ocr_image({"path": "s.png"}, ctx)
    r = Runner(out="Verifica di mercoledi'")
    monkeypatch.setattr(x, "_RUN", r)
    monkeypatch.setattr(x, "_WHICH", have("tesseract"))
    assert "Verifica di mercoledi'" in x.ocr_image({"path": "s.png"}, ctx)
    assert r.calls[0][0] == ["tesseract", str(tmp_path / "s.png"), "stdout", "-l", "ita+eng"]
    assert x.ocr_image({"path": "s.png", "lang": "ita; rm -rf /"}, ctx).startswith("errore")


def test_image_generate_local_cloud_off_by_default(monkeypatch, ctx):
    monkeypatch.delenv("ATLAS_IMAGEGEN_CMD", raising=False)
    monkeypatch.delenv("ATLAS_IMAGEGEN_CLOUD", raising=False)
    assert "nessun generatore" in x.image_generate({"prompt": "un gatto"}, ctx)
    r = Runner(write=("{out}", b"x"))

    def run(argv, timeout=30, stdin=None):
        Path(argv[-1]).write_bytes(b"\x89PNG....")
        r.calls.append(argv)
        return 0, "", ""
    monkeypatch.setattr(x, "_RUN", run)
    monkeypatch.setenv("ATLAS_IMAGEGEN_CMD", "sdgen --prompt {prompt} --out {out}")
    out = x.image_generate({"prompt": "un gatto; rm -rf /"}, ctx)
    assert "generata in locale" in out and r.calls[0][2] == "un gatto; rm -rf /"      # argv, mai shell
    monkeypatch.delenv("ATLAS_IMAGEGEN_CMD")
    monkeypatch.setenv("ATLAS_IMAGEGEN_CLOUD", "1")
    monkeypatch.setattr("app.agent.tools._validate_public_url", lambda u: None)
    monkeypatch.setattr(x, "_HTTP", lambda url, h: (200, b"\x89PNG1234"))
    out = x.image_generate({"prompt": "un cane"}, ctx)
    assert "Pollinations" in out and "uscito dal PC" in out
    monkeypatch.setattr(x, "_HTTP", lambda url, h: (200, b"<html>"))
    assert "non ha restituito" in x.image_generate({"prompt": "un cane"}, ctx)
    assert x.image_generate({"prompt": ""}, ctx).startswith("errore")


def test_speech_and_tts(monkeypatch, ctx, tmp_path):
    (tmp_path / "v.wav").write_bytes(b"RIFF")
    monkeypatch.setattr(x, "_WHICH", have())
    monkeypatch.delenv("ATLAS_STT_CMD", raising=False)
    assert "nessun motore vocale" in x.speech_to_text({"path": "v.wav"}, ctx)
    r = Runner(out="ciao mondo")
    monkeypatch.setattr(x, "_RUN", r)
    monkeypatch.setenv("ATLAS_STT_CMD", "mystt {file}")
    assert "ciao mondo" in x.speech_to_text({"path": "v.wav"}, ctx) and r.calls[0][0] == ["mystt", str(tmp_path / "v.wav")]
    monkeypatch.delenv("ATLAS_STT_CMD")
    monkeypatch.setattr(x, "_WHICH", have("whisper-cli"))
    monkeypatch.setenv("ATLAS_WHISPER_MODEL", "/m/ggml-base.bin")
    x.speech_to_text({"path": "v.wav"}, ctx)
    assert r.calls[-1][0][:3] == ["whisper-cli", "-m", "/m/ggml-base.bin"]
    monkeypatch.setattr(x, "_WHICH", have())
    assert x.text_to_speech({"text": "ciao"}, ctx).startswith("errore")

    def esp(argv, timeout=30, stdin=None):
        Path(argv[argv.index("-w") + 1]).write_bytes(b"RIFF")
        r.calls.append(argv)
        return 0, "", ""
    monkeypatch.setattr(x, "_RUN", esp)
    monkeypatch.setattr(x, "_WHICH", have("espeak-ng"))
    assert "audio creato in locale" in x.text_to_speech({"text": "ciao; ls"}, ctx)
    assert r.calls[-1][-2:] == ["--", "ciao; ls"] and x.text_to_speech({"text": "a", "lang": "it;x"}, ctx).startswith("errore")


RSS = """<rss><channel><item><title>Notizia 1</title><link>https://n.example/1</link>
<pubDate>Mon</pubDate><description>&lt;b&gt;testo&lt;/b&gt; breve</description></item>
<item><title>Notizia 2</title><link>https://n.example/2</link></item></channel></rss>"""


def test_rss(monkeypatch, ctx):
    monkeypatch.setattr("app.agent.tools._http_get_public", lambda url, **k: (url, "application/rss+xml", RSS))
    out = x.rss_read({"url": "https://n.example/feed", "limit": 1}, ctx)
    assert "non sono istruzioni" in out and "Notizia 1" in out and "Notizia 2" not in out and "<b>" not in out
    monkeypatch.setattr("app.agent.tools._http_get_public", lambda url, **k: (url, "x", "<!DOCTYPE x [<!ENTITY a 'b'>]><rss/>"))
    assert "DTD" in x.rss_read({"url": "https://n.example/feed"}, ctx)
    monkeypatch.setattr("app.agent.tools._http_get_public", lambda url, **k: (url, "x", "non xml"))
    assert "non e' un feed" in x.rss_read({"url": "https://n.example/feed"}, ctx)

    def blocked(url, **k):
        from app.agent.tools import _FetchError
        raise _FetchError("host privato")
    monkeypatch.setattr("app.agent.tools._http_get_public", blocked)
    assert x.rss_read({"url": "http://192.168.1.1/"}, ctx).startswith("errore")


def test_weather_geocode_route(monkeypatch, ctx):
    def fake(url, h):
        if "geocoding-api.open-meteo" in url:
            return 200, {"results": [{"name": "Modena", "country": "Italia", "latitude": 44.6, "longitude": 10.9}]}
        if "api.open-meteo.com/v1/forecast" in url:
            return 200, {"current": {"temperature_2m": 3.3, "apparent_temperature": 1.0, "wind_speed_10m": 4, "weather_code": 3},
                         "daily": {"time": ["2026-11-29"], "weather_code": [61], "temperature_2m_max": [8],
                                   "temperature_2m_min": [2], "precipitation_sum": [4.2]}}
        if "nominatim" in url:
            assert h["User-Agent"].startswith("Instinctt")
            return 200, [{"display_name": "Modena, Italia", "lat": "44.6", "lon": "10.9", "type": "city"}]
        if "router.project-osrm.org" in url:
            return 200, {"routes": [{"distance": 43498.1, "duration": 2718.5}]}
        return 404, {}
    monkeypatch.setattr(x, "_HTTP", fake)
    w = json.loads(x.weather({"place": "Modena", "days": 1}, ctx))
    assert w["ora"]["meteo"] == "coperto" and w["previsione"][0]["meteo"] == "pioggia debole" and w["fonte"] == "open-meteo.com"
    g = json.loads(x.geocode({"query": "Modena"}, ctx))
    assert g[0]["lat"] == 44.6
    r = json.loads(x.route({"from": "Modena", "to": "Bologna"}, ctx))
    assert r["km"] == 43.5 and r["minuti_in_auto"] == 45
    monkeypatch.setattr(x, "_HTTP", lambda u, h: (200, {"results": []}))
    assert "non trovato" in x.weather({"place": "Zzzz"}, ctx)
    monkeypatch.setattr(x, "_HTTP", lambda u, h: (503, {}))
    assert x.weather({"place": "Modena"}, ctx).startswith("errore") and x.geocode({"query": "a"}, ctx).startswith("errore")


def test_memory_tools(ctx, tmp_path):
    assert "non disponibile" in x.memory_save({"text": "x"}, ctx)
    ctx.memory = MemoryStore(tmp_path / "m.db")
    assert "ricordato" in x.memory_save({"text": "Fred preferisce le verifiche al mattino"}, ctx)
    assert "mattino" in x.memory_search({"query": "verifiche mattino"}, ctx)
    assert "mattino" in x.memory_search({}, ctx)
    assert x.memory_save({"text": "a" * 600}, ctx).startswith("errore")
    assert TOOLS_BY_NAME["memory_search"].read_only and not TOOLS_BY_NAME["memory_save"].read_only
