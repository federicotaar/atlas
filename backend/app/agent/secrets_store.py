"""Archivio locale dei segreti (token, chiavi): un file solo tuo, permessi 0600.

- Scrittura soltanto: nessuna funzione qui restituisce un valore al modello o alla chat
  (`names()` elenca solo i nomi). I valori vengono messi in os.environ cosi' i connettori
  li trovano come se fossero nel .env.
- Solo nomi ATLAS_* ammessi: un segreto salvato non puo' mai impostare PATH, LD_PRELOAD
  o altre variabili del processo.
- Il file sta in ~/.instinctt/secrets.json (ATLAS_SECRETS_FILE per cambiarlo), fuori dal
  repository e dai log.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import MutableMapping

_NAME = re.compile(r"ATLAS_[A-Z0-9_]{2,60}")


class SecretsError(Exception):
    pass


def secrets_path() -> Path:
    custom = os.environ.get("ATLAS_SECRETS_FILE", "").strip()
    return Path(custom) if custom else Path.home() / ".instinctt" / "secrets.json"


def _read(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items()
            if isinstance(k, str) and isinstance(v, str) and _NAME.fullmatch(k)} \
        if isinstance(data, dict) else {}


def _write(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".secrets-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            os.fchmod(fh.fileno(), 0o600)
            json.dump(data, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def valid_name(name: str) -> bool:
    return bool(_NAME.fullmatch(name or ""))


def save(name: str, value: str, env: MutableMapping[str, str] | None = None,
         path: Path | None = None) -> None:
    if not valid_name(name):
        raise SecretsError(f"nome non ammesso: {name!r}")
    value = (value or "").strip()
    if not value or len(value) > 4096 or any(ord(ch) < 32 for ch in value):
        raise SecretsError("valore vuoto, troppo lungo o con caratteri di controllo")
    p = path or secrets_path()
    data = _read(p)
    data[name] = value
    _write(p, data)
    (os.environ if env is None else env)[name] = value


def delete(name: str, env: MutableMapping[str, str] | None = None,
           path: Path | None = None) -> bool:
    """True se il nome era nell'archivio (e quindi e' stato tolto)."""
    p = path or secrets_path()
    data = _read(p)
    found = name in data
    if found:
        del data[name]
        _write(p, data)
        (os.environ if env is None else env).pop(name, None)
    return found


def names(path: Path | None = None) -> list[str]:
    return sorted(_read(path or secrets_path()))


def load_into_env(env: MutableMapping[str, str] | None = None,
                  path: Path | None = None) -> list[str]:
    """All'avvio: porta i segreti salvati in os.environ (il .env vince se c'e' gia')."""
    target = os.environ if env is None else env
    loaded = []
    for k, v in _read(path or secrets_path()).items():
        if not target.get(k):
            target[k] = v
            loaded.append(k)
    return loaded


def values(path: Path | None = None) -> list[str]:
    """Per il filtro segreti (redazione), mai per il modello."""
    return list(_read(path or secrets_path()).values())
