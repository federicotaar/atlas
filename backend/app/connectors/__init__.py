"""Infrastruttura comune dei connettori (servizi esterni con API gratuita).

Un'unica interfaccia (`base.Connector`): ogni servizio dichiara le sue azioni,
quali sono di sola lettura e quali di scrittura, e quale variabile d'ambiente
contiene il suo token (nel `.env` locale, mai nel codice o nei log). Le
letture passano dallo strumento `connector_read`, le scritture da
`connector_write`, che chiede SEMPRE conferma (anche in yolo).
Aggiungere un servizio = una classe con le sue azioni, registrata in
`registry.py`. Provato solo con risposte simulate: nessun account reale.
"""
from .base import Action, Connector, ConnectorError, HttpTransport  # noqa: F401
from .registry import CONNECTORS, get_connector, status_lines  # noqa: F401
