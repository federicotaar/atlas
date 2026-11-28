from __future__ import annotations

from .base import Action, Connector

_API = "https://api.spotify.com/v1"


class Spotify(Connector):
    name = "spotify"
    label = "Spotify"
    token_env = "ATLAS_SPOTIFY_TOKEN"
    free_note = "API gratuita; il controllo della riproduzione richiede Spotify Premium"
    actions = {
        "now_playing": Action("now_playing", "Brano in riproduzione adesso"),
        "top_tracks": Action("top_tracks", "I tuoi brani piu' ascoltati",
                             params={"limit": "max brani"}),
        "pause": Action("pause", "Mette in pausa la riproduzione (serve Premium)", write=True),
    }

    def _run(self, action, args, token, http, env):
        h = {"Authorization": f"Bearer {token}"}
        if action == "now_playing":
            st, body = http("GET", f"{_API}/me/player/currently-playing", h, None)
            body = self.ok(st, body, "Spotify")
            item = (body or {}).get("item") if isinstance(body, dict) else None
            if not item:
                return {"in_riproduzione": False}
            return {"in_riproduzione": bool(body.get("is_playing")), "brano": item.get("name"),
                    "artisti": [a.get("name") for a in item.get("artists", [])]}
        if action == "top_tracks":
            st, body = http("GET", f"{_API}/me/top/tracks?limit={self.limit(args)}", h, None)
            return [{"brano": t.get("name"), "artisti": [a.get("name") for a in t.get("artists", [])]}
                    for t in (self.ok(st, body, "Spotify") or {}).get("items", [])]
        st, body = http("PUT", f"{_API}/me/player/pause", h, None)
        self.ok(st, body, "Spotify (la pausa richiede Premium e un dispositivo attivo)")
        return {"in_pausa": True}
