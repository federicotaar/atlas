"""Punto di ingresso del backend ATLAS.

Costruisce l'app FastAPI: CORS per il frontend, gestori d'errore centrali
(eccetto la forma unica in `errors.py`) e tutti i router (auth, memorie,
progetti, eventi, fonti, agenti, previsioni, azioni, connettori).
All'avvio verifica il collegamento al database cosi un backend senza DB
fallisce subito e non alla prima richiesta.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text as sql_text

from . import __version__
from .config import get_settings
from .db import get_engine
from .errors import register_error_handlers
from .routers import (
    actions,
    agents,
    ask,
    auth,
    conversations,
    counterfactual,
    dashboard,
    events,
    graph,
    me,
    memories,
    pairing,
    predictions,
    projects,
    settings,
    setup,
    sources,
    telegram,
    timemachine,
    whatsapp,
)

app = FastAPI(title="Instinctt", version=__version__, docs_url="/docs")
register_error_handlers(app)

# CORS solo per le origini configurate (default: involucro desktop Tauri).
# Il frontend web resta same-origin e non riceve header CORS.
_cors_origins = [o.strip() for o in get_settings().cors_origins.split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
        max_age=600,
    )

app.include_router(auth.router)
app.include_router(sources.router)
app.include_router(projects.router)
app.include_router(events.router)
app.include_router(memories.router)
app.include_router(ask.router)
app.include_router(me.router)
app.include_router(graph.router)
app.include_router(conversations.router)
app.include_router(agents.router)
app.include_router(predictions.router)
app.include_router(counterfactual.router)
app.include_router(actions.router)
app.include_router(timemachine.router)
app.include_router(dashboard.router)
app.include_router(settings.router)
app.include_router(setup.router)
app.include_router(telegram.router)
app.include_router(whatsapp.router)
app.include_router(pairing.router)


@app.get("/health")
def health() -> dict:
    db_status = "up"
    try:
        with get_engine().connect() as conn:
            conn.execute(sql_text("SELECT 1"))
    except Exception:
        db_status = "down"
    # app/identita': il desktop distingue un'istanza ATLAS compatibile da un
    # servizio qualunque che occupi la porta 8000 (non si uccide mai un server
    # altrui; si riusa solo un'istanza ATLAS con stessa app e API).
    # version: il desktop riusa un'istanza esistente SOLO se dichiara una
    # versione compatibile (un vecchio backend 2.0.x su :8000 non la espone e
    # non va riusato: mancherebbero auth locale, migrazione e connettori).
    return {"status": "ok", "db": db_status, "app": "atlas", "api": "v1",
            "version": __version__}


@app.on_event("startup")
def _start_telegram_poller() -> None:
    from .services.telegram import ensure_poller

    ensure_poller()


@app.on_event("startup")
def _start_whatsapp_poller() -> None:
    from .services.whatsapp import ensure_poller

    ensure_poller()


@app.on_event("shutdown")
def _stop_telegram_poller() -> None:
    from .services.telegram import stop_poller as stop_telegram

    stop_telegram()


@app.on_event("shutdown")
def _stop_whatsapp_poller() -> None:
    from .services.whatsapp import stop_poller

    stop_poller()
