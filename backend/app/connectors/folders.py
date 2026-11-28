"""File fuori dal workspace, SOLO nelle cartelle che autorizzi tu.

`ATLAS_GRANTED_FOLDERS` nel `.env`: percorsi assoluti separati da `os.pathsep`
(`:` su Linux/Mac, `;` su Windows). Nessuna cartella autorizzata = connettore spento.
Lettura libera dentro le cartelle; la scrittura chiede sempre conferma. Percorsi
risolti con realpath (nessuna fuga con `..` o link simbolici), file sensibili
(`.env`, chiavi, `.git`) sempre negati, dimensioni limitate.
"""
from __future__ import annotations

import os
from pathlib import Path

from .base import Action, Connector, ConnectorError

MAX_READ = 100_000
MAX_WRITE = 200_000
_DENY_NAMES = {".env", ".netrc", ".npmrc", ".pgpass", "id_rsa", "id_ed25519", "id_ecdsa",
               "credentials", "known_hosts"}
_DENY_SUFFIX = (".pem", ".key", ".p12", ".pfx", ".kdbx")
_DENY_PARTS = {".git", ".ssh", ".gnupg", ".aws"}


class Folders(Connector):
    name = "folders"
    label = "Cartelle autorizzate"
    token_env = "ATLAS_GRANTED_FOLDERS"
    free_note = "locale, nessun servizio esterno"
    actions = {
        "list": Action("list", "Elenca una cartella autorizzata",
                       params={"path": "percorso assoluto dentro una cartella autorizzata"},
                       required=("path",)),
        "read": Action("read", "Legge un file di testo",
                       params={"path": "percorso assoluto"}, required=("path",)),
        "write": Action("write", "Scrive (o sovrascrive) un file di testo", write=True,
                        params={"path": "percorso assoluto", "text": "contenuto"},
                        required=("path", "text")),
    }

    @staticmethod
    def roots(env) -> list[Path]:
        raw = (env.get("ATLAS_GRANTED_FOLDERS") or "").strip()
        out = []
        for part in raw.split(os.pathsep):
            part = part.strip()
            if part and os.path.isabs(part):
                out.append(Path(os.path.realpath(part)))
        return out

    def _resolve(self, raw: str, env, must_exist: bool) -> Path:
        roots = self.roots(env)
        if not roots:
            raise ConnectorError("nessuna cartella autorizzata valida in ATLAS_GRANTED_FOLDERS")
        text = str(raw)
        if "\x00" in text or not os.path.isabs(text):
            raise ConnectorError("serve un percorso assoluto dentro una cartella autorizzata")
        target = Path(os.path.realpath(text))
        if not any(target == r or r in target.parents for r in roots):
            raise ConnectorError("percorso fuori dalle cartelle autorizzate")
        rel_parts = {p.lower() for p in target.parts}
        name = target.name.lower()
        if (name in _DENY_NAMES or name.startswith(".env") or name.endswith(_DENY_SUFFIX)
                or rel_parts & _DENY_PARTS):
            raise ConnectorError("file sensibile: l'accesso e' sempre negato")
        if must_exist and not target.exists():
            raise ConnectorError("non esiste")
        return target

    def _run(self, action, args, token, http, env):
        if action == "list":
            d = self._resolve(args["path"], env, True)
            if not d.is_dir():
                raise ConnectorError("non e' una cartella")
            out = []
            for child in sorted(d.iterdir())[:200]:
                if child.name.lower() in _DENY_NAMES or child.name.lower() in _DENY_PARTS:
                    continue
                out.append({"nome": child.name, "tipo": "cartella" if child.is_dir() else "file",
                            "byte": child.stat().st_size if child.is_file() else None})
            return out
        if action == "read":
            f = self._resolve(args["path"], env, True)
            if not f.is_file():
                raise ConnectorError("non e' un file")
            data = f.read_bytes()[:MAX_READ + 1]
            if b"\x00" in data[:2000]:
                raise ConnectorError("file binario: non leggibile come testo")
            text = data[:MAX_READ].decode("utf-8", errors="replace")
            return {"testo": text, "troncato": len(data) > MAX_READ}
        f = self._resolve(args["path"], env, False)
        text = str(args["text"])
        if len(text.encode()) > MAX_WRITE:
            raise ConnectorError("contenuto troppo grande")
        if not f.parent.is_dir():
            raise ConnectorError("la cartella di destinazione non esiste")
        existed = f.exists()
        f.write_text(text, encoding="utf-8")
        return {"scritto": str(f), "sovrascritto": existed}
