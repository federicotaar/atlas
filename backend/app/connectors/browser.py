"""Controllo del browser in locale con Playwright (opzionale, gratis).

Sola lettura: apre pagine web PUBBLICHE e ne restituisce testo e link. Ogni
richiesta di navigazione e' validata (solo http/https su host pubblico, come
fetch_url), quindi niente rete locale o metadati cloud, nemmeno via redirect.
Nessun click, nessun modulo, nessun login: il testo letto e' contenuto non
verificato. Visione: `page_look` (o `look=1`) fa anche uno screenshot della pagina e lo
legge con il modello vision (locale di default; l'immagine non esce dal PC salvo
ATLAS_VISION_CLOUD=1). Attivazione: `pip install playwright` + `playwright install chromium`
e ATLAS_BROWSER=1 nel `.env`.
"""
from __future__ import annotations

from typing import Any, Callable

from .base import Action, Connector, ConnectorError

MAX_TEXT = 20_000
_RUNNER: Callable[..., dict] | None = None   # solo test: sostituisce Playwright
_SHOT_RUNNER: Callable[..., dict] | None = None   # solo test: come sopra, con screenshot


def _url_ok(url: str) -> str | None:
    from ..agent.tools import _validate_public_url
    return _validate_public_url(url)


def _playwright_fetch(url: str, shot: bool = False) -> dict[str, Any]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ConnectorError(
            "Playwright non installato: pip install playwright && playwright install chromium") from exc
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(accept_downloads=False, java_script_enabled=True)
            page = ctx.new_page()

            def guard(route):
                req = route.request
                if req.url.startswith(("http://", "https://")) and _url_ok(req.url):
                    route.abort()
                elif not req.url.startswith(("http://", "https://", "data:", "blob:")):
                    route.abort()
                else:
                    route.continue_()
            page.route("**/*", guard)
            page.goto(url, timeout=20_000, wait_until="domcontentloaded")
            text = page.inner_text("body")
            links = page.eval_on_selector_all(
                "a[href]", "els => els.slice(0, 50).map(e => ({testo: e.innerText.trim(), url: e.href}))")
            out = {"url": page.url, "titolo": page.title(), "testo": text, "link": links}
            if shot:
                out["png"] = page.screenshot(type="png", full_page=False)
            return out
        finally:
            browser.close()


class Browser(Connector):
    name = "browser"
    label = "Browser locale (Playwright)"
    token_env = "ATLAS_BROWSER"
    free_note = "locale, gratis"
    actions = {
        "page_text": Action("page_text", "Testo di una pagina web pubblica (con JavaScript eseguito)",
                            params={"url": "indirizzo http(s)"}, required=("url",)),
        "page_look": Action("page_look", "Screenshot di una pagina web pubblica letto con il modello vision "
                            "(vede layout, immagini, grafici) piu' il testo",
                            params={"url": "indirizzo http(s)", "question": "cosa guardare (facoltativa)"},
                            required=("url",)),
        "page_links": Action("page_links", "Link di una pagina web pubblica",
                             params={"url": "indirizzo http(s)"}, required=("url",)),
    }

    def configured(self, env=None):
        import os
        e = os.environ if env is None else env
        return (e.get("ATLAS_BROWSER") or "").strip() == "1"

    def token(self, env=None):
        return "on" if self.configured(env) else None

    def _run(self, action, args, token, http, env):
        url = str(args["url"]).strip()
        bad = _url_ok(url)
        if bad:
            raise ConnectorError(f"url non consentito: {bad}")
        want_look = action == "page_look" or str(args.get("look", "")).lower() in ("1", "true", "si")
        if want_look:
            data = (_SHOT_RUNNER or (lambda u: _playwright_fetch(u, True)))(url)
        else:
            data = (_RUNNER or _playwright_fetch)(url)
        final = str(data.get("url", url))
        bad = _url_ok(final)
        if bad:
            raise ConnectorError(f"la pagina ha reindirizzato a un indirizzo non consentito: {bad}")
        if action == "page_links":
            return {"url": final, "link": list(data.get("link", []))[:50]}
        out = {"url": final, "titolo": data.get("titolo"),
               "testo": str(data.get("testo", ""))[:MAX_TEXT]}
        if want_look:
            from ..agent.tools import _look
            png = data.get("png")
            out["visione"] = (_look(png, str(args.get("question", ""))) if isinstance(png, bytes)
                              else "errore: screenshot non disponibile")
        return out
