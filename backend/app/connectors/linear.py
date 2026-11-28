from __future__ import annotations

from .base import Action, Connector, ConnectorError


class Linear(Connector):
    name = "linear"
    label = "Linear"
    token_env = "ATLAS_LINEAR_TOKEN"
    free_note = "API gratuita (chiave personale)"
    actions = {
        "list_issues": Action("list_issues", "Ultime issue",
                              params={"limit": "max risultati"}),
        "comment": Action("comment", "Commenta una issue",
                          write=True,
                          params={"issue_id": "id issue", "text": "testo"},
                          required=("issue_id", "text")),
    }

    def _gql(self, http, token, query, variables):
        # le chiavi personali Linear vanno nell'header senza "Bearer"
        st, body = http("POST", "https://api.linear.app/graphql",
                        {"Authorization": token}, {"query": query, "variables": variables})
        body = self.ok(st, body, "Linear")
        if isinstance(body, dict) and body.get("errors"):
            raise ConnectorError("Linear: " + str(body["errors"][0].get("message", "errore")))
        return (body or {}).get("data") or {}

    def _run(self, action, args, token, http, env):
        if action == "list_issues":
            data = self._gql(
                http, token,
                "query($n:Int){issues(first:$n){nodes{identifier title state{name}}}}",
                {"n": self.limit(args)})
            return [{"id": i.get("identifier"), "titolo": i.get("title"),
                     "stato": (i.get("state") or {}).get("name")}
                    for i in (data.get("issues") or {}).get("nodes", [])]
        issue = self.check(args["issue_id"], r"[A-Za-z0-9_-]{1,64}", "issue_id")
        data = self._gql(
            http, token,
            "mutation($i:String!,$b:String!){commentCreate(input:{issueId:$i,body:$b}){success}}",
            {"i": issue, "b": str(args["text"])})
        return {"creato": bool((data.get("commentCreate") or {}).get("success"))}
