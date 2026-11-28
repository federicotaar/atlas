from __future__ import annotations

from urllib.parse import quote

from .base import Action, Connector, ConnectorError


class HomeAssistant(Connector):
    name = "homeassistant"
    label = "Home Assistant"
    token_env = "ATLAS_HOMEASSISTANT_TOKEN"
    extra_env = ("ATLAS_HOMEASSISTANT_URL",)
    free_note = "API locale gratuita (token a lunga durata creato da te)"
    actions = {
        "list_states": Action("list_states", "Stato di tutte le entita'",
                              params={"domain": "filtro opzionale es. light",
                                      "limit": "max risultati"}),
        "get_state": Action("get_state", "Stato di una entita'",
                            params={"entity_id": "es. light.salotto"},
                            required=("entity_id",)),
        "call_service": Action("call_service", "Chiama un servizio (es. light.turn_on)",
                               write=True,
                               params={"domain": "es. light", "service": "es. turn_on",
                                       "entity_id": "entita' bersaglio",
                                       "data": "oggetto opzionale con altri parametri"},
                               required=("domain", "service", "entity_id")),
    }

    def _base(self, env) -> str:
        url = (env.get("ATLAS_HOMEASSISTANT_URL") or "http://homeassistant.local:8123").strip()
        if not url.startswith(("http://", "https://")):
            raise ConnectorError("ATLAS_HOMEASSISTANT_URL deve iniziare con http:// o https://")
        return url.rstrip("/")

    def _run(self, action, args, token, http, env):
        h = {"Authorization": f"Bearer {token}"}
        base = self._base(env)
        if action == "list_states":
            st, body = http("GET", f"{base}/api/states", h, None)
            rows = self.ok(st, body, "Home Assistant stati")
            dom = str(args.get("domain") or "")
            if dom:
                dom = self.check(dom, r"[a-z_0-9]+", "domain")
                rows = [r for r in rows if str(r.get("entity_id", "")).startswith(dom + ".")]
            return [{"entity_id": r.get("entity_id"), "stato": r.get("state"),
                     "nome": (r.get("attributes") or {}).get("friendly_name")}
                    for r in rows[: self.limit(args, 50, 200)]]
        entity = self.check(args["entity_id"], r"[a-z_0-9]+\.[a-z_0-9]+", "entity_id")
        if action == "get_state":
            st, body = http("GET", f"{base}/api/states/{quote(entity)}", h, None)
            r = self.ok(st, body, "Home Assistant stato")
            return {"entity_id": r.get("entity_id"), "stato": r.get("state"),
                    "attributi": r.get("attributes")}
        domain = self.check(args["domain"], r"[a-z_0-9]+", "domain")
        service = self.check(args["service"], r"[a-z_0-9]+", "service")
        data = args.get("data") or {}
        if not isinstance(data, dict):
            raise ConnectorError("data deve essere un oggetto")
        payload = {**data, "entity_id": entity}
        st, body = http("POST", f"{base}/api/services/{domain}/{service}", h, payload)
        self.ok(st, body, "Home Assistant servizio")
        return {"eseguito": f"{domain}.{service}", "entity_id": entity}
