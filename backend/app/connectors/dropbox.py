from __future__ import annotations

from .base import Action, Connector

_API = "https://api.dropboxapi.com/2"


class Dropbox(Connector):
    name = "dropbox"
    label = "Dropbox"
    token_env = "ATLAS_DROPBOX_TOKEN"
    free_note = "API gratuita (token della tua app)"
    actions = {
        "list_folder": Action("list_folder", "Elenca una cartella (vuoto = radice)",
                              params={"path": "percorso, es. /Scuola"}),
        "search": Action("search", "Cerca file per nome", params={"query": "testo"},
                         required=("query",)),
        "create_folder": Action("create_folder", "Crea una cartella", write=True,
                                params={"path": "percorso, es. /Scuola/Nuova"},
                                required=("path",)),
    }

    @staticmethod
    def _path(args, required=False):
        p = str(args.get("path") or "")
        if p in ("", "/") and not required:
            return ""
        if not p.startswith("/") or ".." in p.split("/") or len(p) > 400 or "\x00" in p:
            from .base import ConnectorError
            raise ConnectorError(f"percorso non valido: {p!r}")
        return p

    def _run(self, action, args, token, http, env):
        h = {"Authorization": f"Bearer {token}"}
        if action == "list_folder":
            st, body = http("POST", f"{_API}/files/list_folder", h,
                            {"path": self._path(args), "limit": self.limit(args, 50, 100)})
            return [{"nome": e.get("name"), "tipo": e.get(".tag"), "percorso": e.get("path_display")}
                    for e in (self.ok(st, body, "Dropbox") or {}).get("entries", [])]
        if action == "search":
            st, body = http("POST", f"{_API}/files/search_v2", h,
                            {"query": str(args["query"])[:200], "options": {"max_results": self.limit(args)}})
            out = []
            for m in (self.ok(st, body, "Dropbox") or {}).get("matches", []):
                md = ((m.get("metadata") or {}).get("metadata")) or {}
                out.append({"nome": md.get("name"), "percorso": md.get("path_display")})
            return out
        st, body = http("POST", f"{_API}/files/create_folder_v2", h,
                        {"path": self._path(args, True), "autorename": False})
        self.ok(st, body, "Dropbox")
        return {"creata": True}
