"""Link sicuri monouso per inserire segreti o completare un collegamento OAuth.

Il segreto non passa MAI dalla chat o dai log: Fred apre un link, scrive il valore in una
pagina minima e va dritto nell'archivio locale (secrets_store).

- Server HTTP solo su 127.0.0.1 (porta casuale), acceso al primo link e spento a fine uso.
- Ogni link ha un token casuale di 256 bit, vale 10 minuti, si puo' usare UNA volta.
- Controllo dell'header Host (anti DNS-rebinding), nessuna cache, nessun referrer,
  nessun frame, niente script nella pagina.
- Opzionale: tunnel gratuito Cloudflare (ATLAS_SECURE_TUNNEL=1 e cloudflared installato)
  per aprire il modulo dal telefono. Il modulo resta protetto dal token monouso, ma e'
  raggiungibile da Internet per quei minuti: per questo e' spento di default.
  Il flusso OAuth resta solo locale (il redirect va su questo PC).
"""
from __future__ import annotations

import html
import re
import secrets as _secrets
import shutil
import subprocess
import threading
import time
import urllib.parse
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

TTL_SECONDS = 600
MAX_PENDING = 20
MAX_BODY = 8192
MAX_VALUE = 4096


@dataclass
class Field:
    name: str
    label: str
    secret: bool = True


@dataclass
class Entry:
    token: str
    kind: str                                  # "form" | "oauth"
    service: str
    fields: list[Field]
    on_save: Callable[[dict[str, str]], str] | None = None      # form
    on_code: Callable[[str], str] | None = None                 # oauth
    expires: float = 0.0
    used: bool = False
    result: str = ""


_PAGE = """<!doctype html><html lang="it"><meta charset="utf-8"><title>Instinctt</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<body style="font-family:system-ui;max-width:30rem;margin:3rem auto;padding:0 1rem">
<h2>Instinctt: collega {service}</h2>
<p>Quello che scrivi qui va solo nel file dei segreti di questo PC. Non passa dalla chat,
non finisce nei log e non verra' piu' mostrato.</p>
<form method="post" autocomplete="off">{inputs}<p><button type="submit"
style="padding:.5rem 1rem">Salva</button></p></form>
<p style="color:#666;font-size:.9em">Link monouso, scade tra {minutes} minuti.</p></body></html>"""

_DONE = ("<!doctype html><meta charset=utf-8><body style='font-family:system-ui;max-width:30rem;"
         "margin:3rem auto'><h2>{msg}</h2><p>Puoi chiudere questa pagina.</p></body>")


class SecureLinks:
    def __init__(self, ttl: float = TTL_SECONDS, clock: Callable[[], float] = time.time,
                 tunnel_starter: Callable[[int], tuple[str, Callable[[], None]] | None] | None = None,
                 env: dict[str, str] | None = None):
        self.ttl = ttl
        self.clock = clock
        self._entries: dict[str, Entry] = {}
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0
        self._tunnel_starter = tunnel_starter or _cloudflared
        self._tunnel_stop: Callable[[], None] | None = None
        self.tunnel_host = ""
        import os
        self._env = os.environ if env is None else env

    # --- ciclo di vita ----------------------------------------------------------
    def _ensure_server(self) -> None:
        if self._server is not None:
            return
        links = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "Instinctt"
            sys_version = ""

            def log_message(self, *a: Any) -> None:       # niente log (contengono il token)
                pass

            def _send(self, code: int, body: str) -> None:
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
                self.end_headers()
                self.wfile.write(data)

            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
                return host in ("127.0.0.1", "localhost") or (
                    bool(links.tunnel_host) and host == links.tunnel_host)

            def do_GET(self) -> None:                      # noqa: N802
                if not self._host_ok():
                    return self._send(421, _DONE.format(msg="Indirizzo non valido"))
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/cb":
                    q = urllib.parse.parse_qs(parsed.query)
                    code, st = links.finish_oauth((q.get("state") or [""])[0],
                                                  (q.get("code") or [""])[0],
                                                  (q.get("error") or [""])[0])
                    return self._send(code, _DONE.format(msg=html.escape(st)))
                m = re.fullmatch(r"/s/([A-Za-z0-9_-]{20,80})", parsed.path)
                entry = links.peek(m.group(1), "form") if m else None
                if entry is None:
                    return self._send(404, _DONE.format(msg="Link scaduto o gia' usato"))
                inputs = "".join(
                    f'<p><label>{html.escape(f.label)}<br><input name="{html.escape(f.name)}" '
                    f'type="{"password" if f.secret else "text"}" required maxlength="{MAX_VALUE}" '
                    f'style="width:100%;padding:.4rem" autocomplete="off"></label></p>'
                    for f in entry.fields)
                self._send(200, _PAGE.format(service=html.escape(entry.service), inputs=inputs,
                                             minutes=int(links.ttl // 60)))

            def do_POST(self) -> None:                     # noqa: N802
                if not self._host_ok():
                    return self._send(421, _DONE.format(msg="Indirizzo non valido"))
                m = re.fullmatch(r"/s/([A-Za-z0-9_-]{20,80})", urllib.parse.urlparse(self.path).path)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                if not m or n <= 0 or n > MAX_BODY:
                    return self._send(400, _DONE.format(msg="Richiesta non valida"))
                form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"),
                                             keep_blank_values=True)
                code, msg = links.submit(m.group(1), {k: v[0] for k, v in form.items() if v})
                self._send(code, _DONE.format(msg=html.escape(msg)))

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        with self._lock:
            self._entries.clear()
        if self._tunnel_stop:
            try:
                self._tunnel_stop()
            except Exception:  # noqa: BLE001
                pass
            self._tunnel_stop, self.tunnel_host = None, ""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    # --- voci ---------------------------------------------------------------------
    def _purge(self) -> None:
        now = self.clock()
        for t in [t for t, e in self._entries.items() if e.used or e.expires <= now]:
            if self._entries[t].expires <= now or self._entries[t].used:
                # tengo le voci usate per lo stato, ma fuori dal limite di scadenza
                if self._entries[t].expires <= now - 3600:
                    del self._entries[t]

    def _add(self, entry: Entry) -> None:
        with self._lock:
            self._purge()
            live = [e for e in self._entries.values() if not e.used and e.expires > self.clock()]
            if len(live) >= MAX_PENDING:
                raise RuntimeError("troppi link in sospeso: aspetta che scadano")
            self._entries[entry.token] = entry
        self._ensure_server()

    def peek(self, token: str, kind: str) -> Entry | None:
        with self._lock:
            e = self._entries.get(token)
            if e is None or e.kind != kind or e.used or e.expires <= self.clock():
                return None
            return e

    def create_form(self, service: str, fields: list[Field],
                    on_save: Callable[[dict[str, str]], str]) -> tuple[str, str]:
        """Ritorna (url, token). on_save(valori) salva e ritorna un messaggio."""
        tok = _secrets.token_urlsafe(32)
        self._add(Entry(tok, "form", service, fields, on_save=on_save,
                        expires=self.clock() + self.ttl))
        return self._url(f"/s/{tok}"), tok

    def create_oauth(self, service: str,
                     build_authorize: Callable[[str, str], str],
                     on_code: Callable[[str], str]) -> tuple[str, str]:
        """build_authorize(redirect_uri, state) -> url di consenso. on_code(code) scambia
        il codice e salva. Il redirect e' sempre locale (127.0.0.1)."""
        tok = _secrets.token_urlsafe(32)
        self._ensure_server()
        redirect = f"http://127.0.0.1:{self.port}/cb"
        self._add(Entry(tok, "oauth", service, [], on_code=on_code,
                        expires=self.clock() + self.ttl))
        return build_authorize(redirect, tok), tok

    def redirect_uri(self) -> str:
        self._ensure_server()
        return f"http://127.0.0.1:{self.port}/cb"

    def _url(self, path: str) -> str:
        if (self._env.get("ATLAS_SECURE_TUNNEL") or "").strip() == "1" and not self.tunnel_host:
            started = self._tunnel_starter(self.port)
            if started:
                url, stop = started
                self.tunnel_host = urllib.parse.urlparse(url).hostname or ""
                self._tunnel_stop = stop
        if self.tunnel_host:
            return f"https://{self.tunnel_host}{path}"
        return f"http://127.0.0.1:{self.port}{path}"

    def state(self, token: str) -> str:
        """pending | used | expired | unknown (per `status`)."""
        with self._lock:
            e = self._entries.get(token)
            if e is None:
                return "unknown"
            if e.used:
                return "used"
            return "expired" if e.expires <= self.clock() else "pending"

    def result(self, token: str) -> str:
        with self._lock:
            e = self._entries.get(token)
            return e.result if e else ""

    def _consume(self, token: str, kind: str) -> Entry | None:
        with self._lock:
            e = self._entries.get(token)
            if e is None or e.kind != kind or e.used or e.expires <= self.clock():
                return None
            e.used = True                    # monouso: consumato PRIMA di salvare
            return e

    def submit(self, token: str, values: dict[str, str]) -> tuple[int, str]:
        e = self._consume(token, "form")
        if e is None:
            return 404, "Link scaduto o gia' usato"
        clean: dict[str, str] = {}
        for f in e.fields:
            v = (values.get(f.name) or "").strip()
            if not v or len(v) > MAX_VALUE or any(ord(c) < 32 for c in v):
                e.result = "valore non valido: serve un nuovo link"
                return 400, "Valore non valido. Chiedi a Instinctt un nuovo link."
            clean[f.name] = v
        try:
            e.result = (e.on_save(clean) if e.on_save else "") or "salvato"
        except Exception as exc:  # noqa: BLE001
            e.result = f"errore: {type(exc).__name__}"
            return 500, "Non sono riuscito a salvare. Chiedi un nuovo link."
        self._maybe_close_tunnel()
        return 200, "Salvato. Torna alla chat."

    def finish_oauth(self, state: str, code: str, error: str) -> tuple[int, str]:
        e = self._consume(state, "oauth")
        if e is None:
            return 404, "Link scaduto o gia' usato"
        if error or not code:
            e.result = "consenso negato o annullato"
            return 400, "Collegamento annullato."
        try:
            e.result = (e.on_code(code) if e.on_code else "") or "collegato"
        except Exception as exc:  # noqa: BLE001
            e.result = f"errore: {type(exc).__name__}: {exc}"[:200]
            return 500, "Non sono riuscito a completare il collegamento."
        return 200, "Collegato. Torna alla chat."

    def _maybe_close_tunnel(self) -> None:
        with self._lock:
            pending = any(not e.used and e.expires > self.clock() for e in self._entries.values())
        if not pending and self._tunnel_stop:
            try:
                self._tunnel_stop()
            except Exception:  # noqa: BLE001
                pass
            self._tunnel_stop, self.tunnel_host = None, ""


def _cloudflared(port: int) -> tuple[str, Callable[[], None]] | None:
    """Tunnel gratuito 'quick tunnel': cloudflared tunnel --url http://127.0.0.1:PORT."""
    exe = shutil.which("cloudflared")
    if not exe:
        return None
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    deadline = time.time() + 25
    url = ""
    while time.time() < deadline and proc.stderr is not None:
        line = proc.stderr.readline()
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line or "")
        if m:
            url = m.group(0)
            break
        if proc.poll() is not None:
            break
    if not url:
        proc.terminate()
        return None
    return url, proc.terminate


LINKS = SecureLinks()           # istanza condivisa (i test ne creano di proprie)
