from __future__ import annotations

from .base import Action, Connector


class Notion(Connector):
    name = "notion"
    label = "Notion"
    token_env = "ATLAS_NOTION_TOKEN"
    free_note = "API gratuita (integrazione interna, solo le pagine che le condividi)"
    actions = {
        "search": Action("search", "Cerca pagine condivise con l'integrazione",
                         params={"query": "testo", "limit": "max risultati"}),
        "comment": Action("comment", "Aggiunge un commento a una pagina",
                          write=True,
                          params={"page_id": "id pagina", "text": "testo"},
                          required=("page_id", "text")),
    }

    def _run(self, action, args, token, http, env):
        h = {"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28"}
        if action == "search":
            st, body = http("POST", "https://api.notion.com/v1/search", h,
                            {"query": str(args.get("query") or ""),
                             "page_size": self.limit(args)})
            r = self.ok(st, body, "Notion ricerca")
            out = []
            for p in r.get("results", []):
                title = ""
                for prop in (p.get("properties") or {}).values():
                    if prop.get("type") == "title":
                        title = "".join(t.get("plain_text", "") for t in prop.get("title", []))
                out.append({"id": p.get("id"), "tipo": p.get("object"),
                            "titolo": title, "url": p.get("url")})
            return out
        page = self.check(args["page_id"], r"[0-9a-fA-F-]{32,36}", "page_id")
        st, body = http("POST", "https://api.notion.com/v1/comments", h,
                        {"parent": {"page_id": page},
                         "rich_text": [{"text": {"content": str(args["text"])}}]})
        r = self.ok(st, body, "Notion commento")
        return {"commento": r.get("id")}
