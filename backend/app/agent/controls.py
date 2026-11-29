"""Interruttori espliciti di Instinctt: modo admin, visione dello schermo,
computer isolato (sandbox). Tutti SPENTI all'avvio, solo in memoria del
processo (niente file di stato da manomettere: a ogni riavvio si riparte da
spento), accesi SOLO da Fred da un'interfaccia locale (CLI o web UI) e mai da
un canale remoto o dal modello. Lo spegnimento (/admin off) funziona da
qualsiasi canale.

MODO ADMIN (PC reale): shell completa (bash), pacchetti, file di sistema,
servizi, processi. Resta sempre:
- di default NESSUNA conferma per azione (yolo-admin attivo all'accensione);
  Fred puo' riattivare la conferma di ogni azione con /admin yolo off o dal
  toggle "Chiedi conferma a ogni azione" (mai persistito);
- lista nera di comandi catastrofici (rm -rf /, formattazioni, dd su dischi,
  partizionamento...) e dei dischi/cartelle protetti (il disco da 1 TB di
  Fred e' rilevato in automatico, piu' ATLAS_ADMIN_PROTECTED): negati SEMPRE,
  anche in yolo-admin;
- registro di ogni azione e backup/rollback delle scritture di file;
- kill switch: /admin off.
LIMITE DICHIARATO: la lista nera e' LESSICALE (e confronta i percorsi
risolti): una shell puo' nascondere un comando (variabili, codifiche). Non e'
una sandbox: per questo la conferma resta la difesa vera, e il lavoro rischioso
va fatto nel computer isolato (sandbox.py).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

LOCAL_SOURCES = ("cli", "webui", "desktop")   # canali da cui si puo' ACCENDERE
ADMIN_TIMEOUT_DEFAULT = 120
ADMIN_TIMEOUT_MAX = 600
MAX_OUTPUT = 4000


@dataclass
class Controls:
    admin: bool = False
    yolo_admin: bool = False
    screen: bool = False
    sandbox: bool = False
    sandbox_network: bool = True
    viewer: bool = False
    protected: list[str] = field(default_factory=list)
    protected_note: str = ""

    def kill(self) -> str:
        was = self.admin
        self.admin = False
        self.yolo_admin = False
        return ("Modo admin SPENTO e yolo-admin annullato." if was else
                "Il modo admin era gia' spento (yolo-admin annullato).")


CONTROLS = Controls()


# --- lista nera -------------------------------------------------------------

_SYSTEM_DIRS = ("boot", "etc", "usr", "bin", "sbin", "lib", "lib64", "var", "home",
                "root", "opt", "dev", "proc", "sys", "srv", "snap")
_DENY_SUBSTR = (
    "--no-preserve-root", "mkfs", "wipefs", "fdisk", "parted", "sfdisk", "sgdisk",
    "cfdisk", "blkdiscard", "mkswap", "cryptsetup luksformat", "cryptsetup erase",
    "luksformat", "pvremove", "vgremove", "lvremove", "diskpart", "format c:",
    ":(){ :|:& };:", ":(){:|:&};:", "chmod -r 777 /", "chmod -r 000 /",
    "mv /* ", "> /dev/sd", "> /dev/nvme", "> /dev/mmcblk", "of=/dev/", "shred /dev",
    "shred -", "/dev/zero >", "/dev/urandom >",
)
_RM = re.compile(r"\brm\b([^;&|]*)")
_PIPE_EXEC = re.compile(r"(curl|wget)[^|;]*\|\s*(sudo\s+)?(ba|z|da)?sh\b|base64\s+(-d|--decode)[^|;]*\|\s*(ba|z)?sh\b")


def _norm(cmd: str) -> str:
    return " ".join(cmd.lower().split()).replace('"', "").replace("'", "").replace("\\", "")


def _rm_catastrophic(norm: str) -> str | None:
    for m in _RM.finditer(norm):
        words = m.group(1).split()
        flags = "".join(w for w in words if w.startswith("-"))
        targets = [w for w in words if not w.startswith("-")]
        recursive = "r" in flags.replace("--recursive", "r") or "--recursive" in words
        if not recursive:
            continue
        for t in targets:
            t = t.rstrip("/") or "/"
            if t in ("/", "/*", "~", "$home", "*", "~/*", ".", ".."):
                return "cancellazione ricorsiva di radice, home o cartella corrente"
            parts = [p for p in t.split("/") if p]
            if t.startswith("/") and len(parts) == 1 and parts[0] in _SYSTEM_DIRS:
                return f"cancellazione ricorsiva di una cartella di sistema (/{parts[0]})"
            if t.startswith("/") and len(parts) == 2 and parts[0] in ("etc", "usr", "boot", "var") \
                    and parts[1] in ("lib", "bin", "local", "apt", "dpkg"):
                return "cancellazione ricorsiva di una cartella di sistema"
    return None


def admin_denied(cmd: str, protected: list[str] | None = None, *,
                 strict: bool = False) -> str | None:
    """Motivo del NO assoluto, o None. strict=True (yolo-admin): vieta anche
    scarica-ed-esegui e codifiche eseguite."""
    norm = _norm(cmd)
    for pat in _DENY_SUBSTR:
        if pat in norm:
            return f"comando catastrofico negato sempre ('{pat.strip()}')"
    why = _rm_catastrophic(norm)
    if why:
        return why
    if re.search(r"\bdd\b[^;&|]*\bof=/dev/", norm):
        return "dd verso un dispositivo: negato sempre"
    if strict and _PIPE_EXEC.search(norm):
        return "yolo-admin: scarica-ed-esegui o codifica eseguita non ammessi senza conferma"
    for item in (protected or []):
        p = item.rstrip("/").lower()
        if not p:
            continue
        if re.search(rf"(?<![\w/.-]){re.escape(p)}(?![\w.-])", norm):
            return f"tocca un disco/cartella protetto ({item}): negato sempre"
    # percorsi risolti (symlink compresi) dei token: ../ e link verso aree protette
    for tok in cmd.replace('"', " ").replace("'", " ").split():
        if tok.startswith(("/", "~", ".")) and "=" not in tok:
            try:
                real = os.path.realpath(os.path.expanduser(tok))
            except OSError:
                continue
            for item in (protected or []):
                p = item.rstrip("/")
                if p and (real == p or real.startswith(p + "/")):
                    return f"il percorso risolve dentro un'area protetta ({item}): negato sempre"
    return None


# --- disco da 1 TB protetto ---------------------------------------------------

def detect_protected(lsblk_json: str | None = None,
                     env: dict[str, str] | None = None) -> tuple[list[str], str]:
    """Dispositivi e punti di mount da proteggere: ATLAS_ADMIN_PROTECTED
    (percorsi separati da ':') piu' ogni disco fisico tra 0,9 e 1,1 TB rilevato
    con lsblk. Ritorna (elenco, nota per l'utente)."""
    e = os.environ if env is None else env
    out = [p.strip() for p in (e.get("ATLAS_ADMIN_PROTECTED") or "").split(":") if p.strip()]
    note = ""
    raw = lsblk_json
    if raw is None:
        try:
            raw = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,MOUNTPOINTS"],
                                 capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            raw = ""
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        data = {}
    found = False

    def walk(node, inside_big):
        nonlocal found
        size = int(node.get("size") or 0)
        big = inside_big or (node.get("type") == "disk" and 0.9e12 <= size <= 1.1e12)
        if big:
            found = True
            out.append("/dev/" + node["name"])
            for mp in node.get("mountpoints") or []:
                if mp and mp not in ("[SWAP]", "/", "/boot", "/boot/efi"):
                    out.append(mp)
        for child in node.get("children") or []:
            walk(child, big)
    for dev in data.get("blockdevices") or []:
        walk(dev, False)
    uniq = list(dict.fromkeys(out))
    if found:
        note = "disco da ~1 TB rilevato e protetto: " + ", ".join(uniq)
    elif uniq:
        note = "protetti (da ATLAS_ADMIN_PROTECTED): " + ", ".join(uniq)
    else:
        note = ("nessun disco da 1 TB rilevato (lsblk assente o diverso): imposta "
                "ATLAS_ADMIN_PROTECTED=/dev/sdX:/mnt/punto per proteggerlo")
    return uniq, note


def set_admin(on: bool, source: str, *, lsblk_json: str | None = None) -> str:
    """Accende/spegne il modo admin. Accendere e' consentito solo da CLI/web/
    desktop locali; spegnere da ovunque."""
    if not on:
        return CONTROLS.kill()
    if source not in LOCAL_SOURCES:
        return ("Il modo admin si accende solo dalla CLI o dalla web UI locale, "
                "mai da un canale remoto. (Spegnerlo funziona da ovunque: /admin off)")
    CONTROLS.protected, CONTROLS.protected_note = detect_protected(lsblk_json)
    CONTROLS.admin = True
    CONTROLS.yolo_admin = True  # default: nessuna conferma per azione (scelta di Fred)
    return ADMIN_ON_TEXT + "\nProtezioni: " + CONTROLS.protected_note


ADMIN_ON_TEXT = (
    "MODO ADMIN ACCESO. Instinctt puo' proporre comandi di shell completi sul tuo PC: "
    "installare e rimuovere pacchetti, modificare file di sistema, gestire servizi e "
    "processi, toccare file ovunque. Le azioni partono SENZA chiedere conferma "
    "(puoi riattivarla con /admin yolo off o dal toggle nelle impostazioni). RISCHI: un "
    "comando sbagliato puo' rompere il sistema o cancellare dati; un testo letto da una "
    "pagina o da un file (prompt injection) puo' spingere il modello a eseguire comandi "
    "dannosi. Restano negati sempre i comandi catastrofici, i percorsi di sistema protetti, "
    "i dischi protetti e scarica-ed-esegui, ma il filtro e' lessicale, non una sandbox. Registro azioni e backup dei file in ~/.instinctt/admin. "
    "Spegni con /admin off (anche da Telegram/WhatsApp). Si spegne da solo al riavvio. "
    "Per lavori rischiosi usa il computer isolato (/sandbox).")


def set_yolo_admin(on: bool, source: str) -> str:
    if not on:
        CONTROLS.yolo_admin = False
        return "Conferma per ogni azione ATTIVA: ogni azione admin chiede conferma."
    if source not in LOCAL_SOURCES:
        return "yolo-admin si accende solo dalla CLI o dalla web UI locale."
    if not CONTROLS.admin:
        return "Prima accendi il modo admin (/admin on)."
    CONTROLS.yolo_admin = True
    return ("YOLO-ADMIN ACCESO: i comandi admin partono SENZA conferma. "
            "Restano negati i comandi catastrofici, i dischi protetti e scarica-ed-esegui. "
            "Spegni con /admin off.")


# --- registro e backup --------------------------------------------------------

def admin_dir(env: dict[str, str] | None = None) -> Path:
    e = os.environ if env is None else env
    base = e.get("ATLAS_ADMIN_DIR") or str(Path.home() / ".instinctt" / "admin")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_action(kind: str, detail: str, result: str = "", backup_id: str = "") -> None:
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "detail": detail[:2000],
           "result": result[:500], "backup": backup_id,
           "yolo_admin": CONTROLS.yolo_admin}
    with open(admin_dir() / "log.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def read_log(n: int = 20) -> list[dict]:
    p = admin_dir() / "log.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()[-n:]]


def backup_file(path: Path) -> str:
    bid = time.strftime("%Y%m%d-%H%M%S") + f"-{time.monotonic_ns() % 100000:05d}"
    d = admin_dir() / "backups" / bid
    d.mkdir(parents=True)
    existed = path.exists() and path.is_file()
    if existed:
        shutil.copy2(path, d / "content")
    (d / "meta.json").write_text(json.dumps({"path": str(path), "existed": existed}))
    return bid


def rollback(backup_id: str) -> str:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9]{5}", backup_id):
        return "errore: id di backup non valido"
    d = admin_dir() / "backups" / backup_id
    if not (d / "meta.json").exists():
        return "errore: backup non trovato"
    meta = json.loads((d / "meta.json").read_text())
    target = Path(meta["path"])
    if meta["existed"]:
        shutil.copy2(d / "content", target)
        msg = f"ripristinato {target} alla versione precedente"
    else:
        if target.exists():
            target.unlink()
        msg = f"rimosso {target} (non esisteva prima)"
    log_action("rollback", str(target), msg, backup_id)
    return msg


# --- esecuzione -----------------------------------------------------------------

def _clip(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n...[troncato]"


def _admin_env() -> dict[str, str]:
    keep = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "DISPLAY", "TERM", "XDG_RUNTIME_DIR")
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    return env


def run_admin_shell(command: str, timeout: int | None = None,
                    runner: Callable[..., subprocess.CompletedProcess] | None = None) -> str:
    cmd = command.strip()
    if not cmd:
        return "errore: comando vuoto"
    if not CONTROLS.admin:
        return "modo admin spento"
    why = admin_denied(cmd, CONTROLS.protected, strict=CONTROLS.yolo_admin)
    if why:
        log_action("shell", cmd, "NEGATO: " + why)
        return f"NEGATO: {why}"
    t = max(1, min(int(timeout or ADMIN_TIMEOUT_DEFAULT), ADMIN_TIMEOUT_MAX))
    run = runner or subprocess.run
    try:
        proc = run(["bash", "-c", cmd], capture_output=True, text=True, timeout=t,
                   errors="replace", env=_admin_env(), stdin=subprocess.DEVNULL,
                   cwd=str(Path.home()))
    except subprocess.TimeoutExpired:
        log_action("shell", cmd, f"timeout {t}s")
        return f"errore: oltre il timeout di {t}s, terminato"
    except FileNotFoundError:
        return "errore: serve bash (Linux/Mac; su Windows usa WSL)"
    out = (proc.stdout or "") + (proc.stderr or "")
    log_action("shell", cmd, f"exit {proc.returncode}")
    return _clip(f"exit {proc.returncode}\n{out}" if out else f"exit {proc.returncode}")


def write_admin_file(path: str, content: str) -> str:
    if not CONTROLS.admin:
        return "modo admin spento"
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        return "errore: serve un percorso assoluto"
    real = Path(os.path.realpath(p))
    norm = str(real).replace("\\", "/")
    adm = str(Path(os.path.realpath(admin_dir()))).replace("\\", "/")
    if any(x in norm for x in ("app/agent/", "app/agent_cli.py", "/.instinctt/admin/")) or \
            norm == adm or norm.startswith(adm + "/"):
        return "NEGATO: strato di sicurezza e registro admin non modificabili dagli strumenti"
    why = admin_denied("touch " + str(real), CONTROLS.protected)
    if why:
        log_action("write", str(real), "NEGATO: " + why)
        return f"NEGATO: {why}"
    if len(content.encode()) > 500_000:
        return "errore: contenuto troppo grande"
    if not real.parent.is_dir():
        return "errore: la cartella di destinazione non esiste"
    bid = backup_file(real)
    try:
        real.write_text(content, encoding="utf-8")
    except OSError as exc:
        log_action("write", str(real), f"errore: {exc}", bid)
        return f"errore: {exc} (serve un comando con sudo? proponilo con admin_shell)"
    log_action("write", str(real), "scritto", bid)
    return f"scritto {real}; per annullare: admin_rollback {bid}"
