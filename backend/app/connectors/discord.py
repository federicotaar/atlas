from __future__ import annotations

from .base import Action, Connector

_API = "https://discord.com/api/v10"


class Discord(Connector):
    name = "discord"
    label = "Discord"
    token_env = "ATLAS_DISCORD_TOKEN"
    free_note = "API gratuita (bot token del tuo bot)"
    actions = {
        "list_channels": Action("list_channels", "Canali di un server in cui e' il bot",
                                params={"guild_id": "id server"}, required=("guild_id",)),
        "read_messages": Action("read_messages", "Ultimi messaggi di un canale",
                                params={"channel_id": "id canale", "limit": "max messaggi"},
                                required=("channel_id",)),
        "post_message": Action("post_message", "Scrive un messaggio in un canale", write=True,
                               params={"channel_id": "id canale", "text": "testo"},
                               required=("channel_id", "text")),
    }

    def _run(self, action, args, token, http, env):
        h = {"Authorization": f"Bot {token}", "User-Agent": "Instinctt (local)"}
        if action == "list_channels":
            g = self.check(args["guild_id"], r"\d{5,25}", "guild_id")
            st, body = http("GET", f"{_API}/guilds/{g}/channels", h, None)
            return [{"id": c.get("id"), "nome": c.get("name"), "tipo": c.get("type")}
                    for c in self.ok(st, body, "Discord") or []]
        ch = self.check(args["channel_id"], r"\d{5,25}", "channel_id")
        if action == "read_messages":
            st, body = http("GET", f"{_API}/channels/{ch}/messages?limit={self.limit(args, 10, 50)}",
                            h, None)
            return [{"autore": (m.get("author") or {}).get("username"),
                     "testo": str(m.get("content", ""))[:1000], "quando": m.get("timestamp")}
                    for m in self.ok(st, body, "Discord") or []]
        st, body = http("POST", f"{_API}/channels/{ch}/messages", h,
                        {"content": str(args["text"])[:2000]})
        body = self.ok(st, body, "Discord")
        return {"inviato": True, "id": (body or {}).get("id")}
