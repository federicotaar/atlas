"""Google con un solo accesso OAuth: Calendar, Drive, Docs, Sheets, Tasks, Classroom.

Credenziali nel `.env` locale, in uno di due modi:
- ATLAS_GOOGLE_TOKEN: un access token OAuth (scade dopo circa un'ora);
- ATLAS_GOOGLE_CLIENT_ID + ATLAS_GOOGLE_CLIENT_SECRET + ATLAS_GOOGLE_REFRESH_TOKEN:
  il token viene rinnovato da solo (in modalita' test Google fa scadere il refresh
  token dopo 7 giorni).
Gmail non e' incluso: lettura e bozze restano un passo separato, mai invio.
"""
from __future__ import annotations

import urllib.parse
from datetime import datetime, timezone

from .base import Action, Connector, ConnectorError

_ID = r"[A-Za-z0-9_-]{5,128}"
_TIME = r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:\d{2})?)?"


class Google(Connector):
    name = "google"
    label = "Google"
    token_env = "ATLAS_GOOGLE_TOKEN"
    free_note = "API gratuite (app in modalita' test, solo il tuo account)"
    actions = {
        "calendar_list": Action("calendar_list", "Prossimi eventi del calendario principale",
                                params={"limit": "max eventi"}),
        "calendar_create": Action(
            "calendar_create", "Crea un evento nel calendario principale", write=True,
            params={"summary": "titolo", "start": "inizio ISO 8601 (es. 2026-12-01T15:00:00+01:00)",
                    "end": "fine ISO 8601", "description": "descrizione (facoltativa)"},
            required=("summary", "start", "end")),
        "drive_search": Action("drive_search", "Cerca file su Drive per nome",
                               params={"query": "testo nel nome", "limit": "max risultati"},
                               required=("query",)),
        "docs_read": Action("docs_read", "Legge il testo di un Google Doc",
                            params={"doc_id": "id del documento"}, required=("doc_id",)),
        "sheets_read": Action("sheets_read", "Legge un intervallo di un foglio",
                              params={"sheet_id": "id del foglio", "range": "es. Foglio1!A1:D20"},
                              required=("sheet_id", "range")),
        "tasks_list": Action("tasks_list", "Attivita' della lista predefinita",
                             params={"limit": "max risultati"}),
        "tasks_add": Action("tasks_add", "Aggiunge un'attivita'", write=True,
                            params={"title": "titolo", "due": "scadenza AAAA-MM-GG (facoltativa)"},
                            required=("title",)),
        "classroom_courses": Action("classroom_courses", "Corsi di Classroom attivi"),
        "classroom_coursework": Action("classroom_coursework", "Compiti di un corso",
                                       params={"course_id": "id corso", "limit": "max risultati"},
                                       required=("course_id",)),
    }

    # --- credenziali ---
    def _refresh_vars(self, env):
        keys = ("ATLAS_GOOGLE_CLIENT_ID", "ATLAS_GOOGLE_CLIENT_SECRET", "ATLAS_GOOGLE_REFRESH_TOKEN")
        vals = [(env.get(k) or "").strip() for k in keys]
        return vals if all(vals) else None

    def token(self, env=None):
        import os
        e = os.environ if env is None else env
        direct = (e.get(self.token_env) or "").strip()
        if direct:
            return direct
        return "refresh" if self._refresh_vars(e) else None

    def _access(self, token, http, env):
        rv = self._refresh_vars(env)
        if token != "refresh" or rv is None:
            return token
        form = urllib.parse.urlencode({
            "client_id": rv[0], "client_secret": rv[1], "refresh_token": rv[2],
            "grant_type": "refresh_token"})
        st, body = http("POST", "https://oauth2.googleapis.com/token", {}, form)
        if st >= 400 or not isinstance(body, dict) or not body.get("access_token"):
            raise ConnectorError(
                "Google: rinnovo del token non riuscito (refresh token scaduto o revocato? "
                "In modalita' test dura 7 giorni): rifai il collegamento, vedi docs/CONNECTORS.md")
        return body["access_token"]

    def _get(self, http, tok, url, what):
        st, body = http("GET", url, {"Authorization": f"Bearer {tok}"}, None)
        return self.ok(st, body, what)

    # --- azioni ---
    def _run(self, action, args, token, http, env):
        tok = self._access(token, http, env)
        h = {"Authorization": f"Bearer {tok}"}
        q = urllib.parse.quote
        if action == "calendar_list":
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            body = self._get(http, tok,
                             "https://www.googleapis.com/calendar/v3/calendars/primary/events"
                             f"?singleEvents=true&orderBy=startTime&timeMin={q(now)}"
                             f"&maxResults={self.limit(args)}", "Calendar")
            return [{"id": e.get("id"), "titolo": e.get("summary"),
                     "inizio": (e.get("start") or {}).get("dateTime") or (e.get("start") or {}).get("date"),
                     "fine": (e.get("end") or {}).get("dateTime") or (e.get("end") or {}).get("date")}
                    for e in (body or {}).get("items", [])]
        if action == "calendar_create":
            start = self.check(args["start"], _TIME, "start")
            end = self.check(args["end"], _TIME, "end")
            ev = {"summary": str(args["summary"])[:300]}
            if args.get("description"):
                ev["description"] = str(args["description"])[:4000]
            key = "dateTime" if "T" in start else "date"
            ev["start"] = {key: start}
            ev["end"] = {("dateTime" if "T" in end else "date"): end}
            st, body = http("POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                            h, ev)
            body = self.ok(st, body, "Calendar")
            return {"creato": True, "id": (body or {}).get("id"), "link": (body or {}).get("htmlLink")}
        if action == "drive_search":
            term = str(args["query"]).replace("\\", " ").replace("'", " ")[:100]
            query = f"name contains '{term}' and trashed=false"
            body = self._get(http, tok,
                             f"https://www.googleapis.com/drive/v3/files?pageSize={self.limit(args)}"
                             f"&fields=files(id,name,mimeType,modifiedTime)&q={q(query)}", "Drive")
            return [{"id": f.get("id"), "nome": f.get("name"), "tipo": f.get("mimeType"),
                     "modificato": f.get("modifiedTime")} for f in (body or {}).get("files", [])]
        if action == "docs_read":
            doc = self.check(args["doc_id"], _ID, "doc_id")
            body = self._get(http, tok, f"https://docs.googleapis.com/v1/documents/{doc}", "Docs")
            parts = []
            for el in ((body or {}).get("body") or {}).get("content", []):
                for pe in (el.get("paragraph") or {}).get("elements", []):
                    parts.append((pe.get("textRun") or {}).get("content", ""))
            return {"titolo": (body or {}).get("title"), "testo": "".join(parts)[:20000]}
        if action == "sheets_read":
            sid = self.check(args["sheet_id"], _ID, "sheet_id")
            rng = self.check(args["range"], r"[^\x00-\x1f?#&]{1,100}", "range")
            body = self._get(http, tok,
                             f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{q(rng)}",
                             "Sheets")
            return {"intervallo": (body or {}).get("range"),
                    "righe": ((body or {}).get("values") or [])[:200]}
        if action == "tasks_list":
            body = self._get(http, tok,
                             "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks"
                             f"?showCompleted=false&maxResults={self.limit(args)}", "Tasks")
            return [{"id": t.get("id"), "titolo": t.get("title"), "scadenza": t.get("due")}
                    for t in (body or {}).get("items", [])]
        if action == "tasks_add":
            task = {"title": str(args["title"])[:1000]}
            if args.get("due"):
                due = self.check(args["due"], r"\d{4}-\d{2}-\d{2}", "due")
                task["due"] = due + "T00:00:00.000Z"
            st, body = http("POST", "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks", h, task)
            body = self.ok(st, body, "Tasks")
            return {"creato": True, "id": (body or {}).get("id")}
        if action == "classroom_courses":
            body = self._get(http, tok,
                             "https://classroom.googleapis.com/v1/courses?courseStates=ACTIVE",
                             "Classroom")
            return [{"id": c.get("id"), "nome": c.get("name"), "sezione": c.get("section")}
                    for c in (body or {}).get("courses", [])]
        course = self.check(args["course_id"], r"[A-Za-z0-9_-]{1,40}", "course_id")
        body = self._get(http, tok,
                         f"https://classroom.googleapis.com/v1/courses/{course}/courseWork"
                         f"?pageSize={self.limit(args)}", "Classroom")
        return [{"id": w.get("id"), "titolo": w.get("title"), "scadenza": w.get("dueDate"),
                 "stato": w.get("state")} for w in (body or {}).get("courseWork", [])]
