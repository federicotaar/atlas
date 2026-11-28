from __future__ import annotations

from .base import Connector
from .browser import Browser
from .discord import Discord
from .dropbox import Dropbox
from .folders import Folders
from .github import GitHub
from .google import Google
from .homeassistant import HomeAssistant
from .linear import Linear
from .notion import Notion
from .slack import Slack
from .spotify import Spotify

CONNECTORS: dict[str, Connector] = {
    c.name: c for c in (GitHub(), Google(), HomeAssistant(), Slack(), Notion(), Linear(),
                 Discord(), Spotify(), Dropbox(), Folders(), Browser())}


def get_connector(name: str) -> Connector | None:
    return CONNECTORS.get(name)


def status_lines(env=None) -> list[str]:
    """Una riga per connettore: collegato o no, azioni, quali scrivono."""
    out = []
    for c in CONNECTORS.values():
        acts = ", ".join(f"{a.name}{' (scrive)' if a.write else ''}" for a in c.actions.values())
        state = "collegato" if c.configured(env) else f"non collegato ({c.token_env})"
        out.append(f"{c.name}: {state}; azioni: {acts}")
    return out
