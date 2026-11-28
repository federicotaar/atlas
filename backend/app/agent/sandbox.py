"""Il computer isolato di Instinctt ("un pc tutto suo"): un container Docker con
schermo virtuale, desktop leggero, Chromium, shell e file propri.

Isolamento: nessun accesso ai file reali di Fred salvo cartelle montate da lui
(ATLAS_SANDBOX_MOUNTS, in sola lettura di default), nessun docker.sock, limiti di
RAM/CPU/processi, `no-new-privileges`, rete spegnibile (/sandbox network off).
Dentro il container l'agente e' root: i diritti admin li' sono liberi (e' un
computer usa e getta con volume persistente), ma restano confinati. Viewer noVNC
SOLA LETTURA solo su localhost e solo se Fred lo accende. Ogni comando e' nel
registro. Lavora senza finestra: nulla da guardare, a meno che lo voglia.

Prerequisito: Docker installato e avviato (l'immagine si costruisce da sola).
Nota: un container condivide il kernel dell'host: isola molto piu' di un processo,
ma non e' una macchina virtuale.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Callable

IMAGE = "instinctt-sandbox:1"
NAME = "instinctt-sandbox"
VOLUME = "instinctt-sandbox-data"
VIEWER_URL = "http://127.0.0.1:6080/vnc.html?autoconnect=1&view_only=1"
EXEC_TIMEOUT_DEFAULT = 120
EXEC_TIMEOUT_MAX = 900
BUILD_TIMEOUT = 1800
MAX_OUTPUT = 4000

DOCKER_HELP = ("Docker non e' installato o non e' avviato. Prerequisito (una volta sola): "
               "su Ubuntu `sudo apt install docker.io`, poi `sudo usermod -aG docker $USER` "
               "e riavvia la sessione. Il resto (immagine, container) lo faccio io.")

Runner = Callable[[list[str], int], tuple[int, str]]


class SandboxError(Exception):
    pass


def docker_runner(args: list[str], timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run(["docker", *args], capture_output=True, text=True,
                           timeout=timeout, errors="replace", stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return 127, "docker non trovato"
    except subprocess.TimeoutExpired:
        return 124, f"oltre il timeout di {timeout}s"
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _clip(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n...[troncato]"


_MOUNT_DENY_EXACT = ("/", "/home", "/root", "/etc", "/var", "/usr", "/boot", "/dev", "/proc", "/sys")
_MOUNT_DENY_PARTS = (".ssh", ".gnupg", ".aws", ".config/gcloud", "docker.sock")


def parse_mounts(raw: str, protected: list[str] | None = None,
                 home: str | None = None) -> list[str]:
    """ATLAS_SANDBOX_MOUNTS: voci `host:container[:rw]` separate da virgola.
    Ritorna gli argomenti `-v`. Sola lettura salvo :rw esplicito."""
    args: list[str] = []
    home = os.path.realpath(home or str(Path.home()))
    for entry in [e.strip() for e in (raw or "").split(",") if e.strip()]:
        parts = entry.split(":")
        if len(parts) not in (2, 3) or (len(parts) == 3 and parts[2] not in ("rw", "ro")):
            raise SandboxError(f"montaggio non valido: {entry!r} (host:container[:rw])")
        host, cont = parts[0], parts[1]
        mode = parts[2] if len(parts) == 3 else "ro"
        if not os.path.isabs(host) or not cont.startswith("/") or ".." in cont.split("/"):
            raise SandboxError(f"montaggio non valido: {entry!r} (percorsi assoluti)")
        real = os.path.realpath(host)
        if real in _MOUNT_DENY_EXACT or real == home or any(p in real for p in _MOUNT_DENY_PARTS):
            raise SandboxError(f"cartella troppo sensibile per essere montata: {host}")
        for item in (protected or []):
            p = item.rstrip("/")
            if p and (real == p or real.startswith(p + "/")):
                raise SandboxError(f"{host} e' un'area protetta: non si monta")
        args += ["-v", f"{real}:{cont}:{mode}"]
    return args


class Sandbox:
    def __init__(self, runner: Runner | None = None, env: dict[str, str] | None = None,
                 build_dir: Path | None = None, log_dir: Path | None = None):
        self.run = runner or docker_runner
        self.env = os.environ if env is None else env
        self.build_dir = build_dir
        self.log_dir = log_dir

    # --- stato -----------------------------------------------------------------
    def docker_ok(self) -> bool:
        rc, _ = self.run(["info", "--format", "{{.ServerVersion}}"], 20)
        return rc == 0

    def state(self) -> str:
        rc, out = self.run(["inspect", "-f", "{{.State.Status}}", NAME], 20)
        return out.strip() if rc == 0 else "assente"

    def status(self) -> str:
        if not self.docker_ok():
            return "Docker non disponibile. " + DOCKER_HELP
        st = self.state()
        lines = [f"computer isolato: {st}"]
        if st == "running":
            lines.append("rete: " + ("accesa" if self._net_on() else "SPENTA"))
        return "\n".join(lines)

    def _net_on(self) -> bool:
        rc, out = self.run(["inspect", "-f", "{{json .NetworkSettings.Networks}}", NAME], 20)
        return rc == 0 and "bridge" in out

    # --- ciclo di vita -----------------------------------------------------------
    def _find_build_dir(self) -> Path:
        cands = [self.build_dir, Path(self.env.get("ATLAS_SANDBOX_DIR", "")) if
                 self.env.get("ATLAS_SANDBOX_DIR") else None,
                 Path(__file__).resolve().parents[3] / "sandbox"]
        for c in cands:
            if c and (c / "Dockerfile").is_file():
                return c
        raise SandboxError("cartella sandbox/ con il Dockerfile non trovata (ATLAS_SANDBOX_DIR)")

    def ensure_image(self) -> str:
        rc, _ = self.run(["image", "inspect", IMAGE], 30)
        if rc == 0:
            return "immagine pronta"
        rc, out = self.run(["build", "-t", IMAGE, str(self._find_build_dir())], BUILD_TIMEOUT)
        if rc != 0:
            raise SandboxError("costruzione dell'immagine fallita: " + _clip(out)[-800:])
        return "immagine costruita"

    def start(self, protected: list[str] | None = None) -> str:
        if not self.docker_ok():
            raise SandboxError(DOCKER_HELP)
        st = self.state()
        if st == "running":
            return "gia' acceso"
        if st != "assente":
            rc, out = self.run(["start", NAME], 60)
            if rc != 0:
                raise SandboxError(_clip(out))
            return "riacceso (stessi file di prima)"
        built = self.ensure_image()
        mounts = parse_mounts(self.env.get("ATLAS_SANDBOX_MOUNTS", ""), protected)
        mem = self.env.get("ATLAS_SANDBOX_MEMORY", "2g")
        cpus = self.env.get("ATLAS_SANDBOX_CPUS", "2")
        for val, pat, what in ((mem, r"\d+[mg]", "ATLAS_SANDBOX_MEMORY"),
                               (cpus, r"\d+(\.\d+)?", "ATLAS_SANDBOX_CPUS")):
            if not re.fullmatch(pat, val):
                raise SandboxError(f"{what} non valido: {val!r}")
        args = ["run", "-d", "--init", "--name", NAME, "--hostname", "instinctt-pc",
                "--memory", mem, "--memory-swap", mem, "--cpus", cpus,
                "--pids-limit", "1024", "--security-opt", "no-new-privileges",
                "-v", f"{VOLUME}:/root", "-p", "127.0.0.1:6080:6080", *mounts, IMAGE]
        rc, out = self.run(args, 120)
        if rc != 0:
            raise SandboxError(_clip(out))
        return f"{built}; computer isolato acceso (RAM {mem}, CPU {cpus}, rete accesa)"

    def stop(self) -> str:
        self.run(["stop", "-t", "5", NAME], 60)
        return "computer isolato spento (i file restano)"

    def reset(self, wipe: bool = False) -> str:
        self.run(["rm", "-f", NAME], 60)
        if wipe:
            self.run(["volume", "rm", "-f", VOLUME], 60)
            return "computer isolato eliminato, file compresi"
        return "container ricreabile da zero; i file nel volume restano"

    def network(self, on: bool) -> str:
        if self.state() != "running":
            raise SandboxError("il computer isolato non e' acceso")
        cmd = ["network", "connect" if on else "disconnect", "bridge", NAME]
        rc, out = self.run(cmd, 30)
        if rc != 0 and not ("already" in out or "is not connected" in out):
            raise SandboxError(_clip(out))
        return "rete del computer isolato " + ("ACCESA" if on else "SPENTA")

    def viewer(self, on: bool) -> str:
        if self.state() != "running":
            raise SandboxError("il computer isolato non e' acceso")
        rc, out = self.run(["exec", NAME, "start-viewer" if on else "stop-viewer"], 30)
        if rc != 0:
            raise SandboxError(_clip(out))
        return (f"viewer SOLA LETTURA acceso: {VIEWER_URL} (solo su questo PC)" if on
                else "viewer spento")

    # --- uso -----------------------------------------------------------------------
    def _log(self, kind: str, detail: str, result: str) -> None:
        d = self.log_dir
        if d is None:
            from .controls import admin_dir
            d = admin_dir()
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "sandbox_" + kind,
               "detail": detail[:2000], "result": result[:300]}
        with open(Path(d) / "sandbox-log.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def exec(self, command: str, timeout: int | None = None) -> str:
        if not command.strip():
            return "errore: comando vuoto"
        if self.state() != "running":
            raise SandboxError("il computer isolato non e' acceso (/sandbox on)")
        t = max(1, min(int(timeout or EXEC_TIMEOUT_DEFAULT), EXEC_TIMEOUT_MAX))
        rc, out = self.run(["exec", "-e", "DISPLAY=:99", "-w", "/root", NAME,
                            "bash", "-lc", command], t)
        self._log("exec", command, f"exit {rc}")
        return _clip(f"exit {rc}\n{out}" if out else f"exit {rc}")

    _KEYS = re.compile(r"[A-Za-z0-9_+]{1,40}")

    def gui(self, action: str, x: int | None = None, y: int | None = None,
            text: str = "") -> str:
        if self.state() != "running":
            raise SandboxError("il computer isolato non e' acceso")
        base = ["exec", "-e", "DISPLAY=:99", NAME, "xdotool"]
        if action == "click":
            if x is None or y is None or not (0 <= int(x) < 5000 and 0 <= int(y) < 5000):
                raise SandboxError("click: servono x e y nello schermo")
            cmd = base + ["mousemove", str(int(x)), str(int(y)), "click", "1"]
        elif action == "type":
            cmd = base + ["type", "--delay", "20", "--", str(text)[:2000]]
        elif action == "key":
            if not self._KEYS.fullmatch(str(text)):
                raise SandboxError("key: nome tasto non valido (es. Return, ctrl+l)")
            cmd = base + ["key", str(text)]
        else:
            raise SandboxError("azione gui sconosciuta: click, type, key")
        rc, out = self.run(cmd, 30)
        self._log("gui", f"{action} {x} {y} {text[:60]}", f"exit {rc}")
        return f"exit {rc}" + (f"\n{out}" if out.strip() else "")

    def screenshot(self, dest_dir: Path) -> Path:
        if self.state() != "running":
            raise SandboxError("il computer isolato non e' acceso")
        rc, out = self.run(["exec", "-e", "DISPLAY=:99", NAME, "scrot", "-o", "/tmp/shot.png"], 30)
        if rc != 0:
            raise SandboxError("screenshot fallito: " + _clip(out))
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"sandbox-{time.strftime('%Y%m%d-%H%M%S')}.png"
        rc, out = self.run(["cp", f"{NAME}:/tmp/shot.png", str(dest)], 30)
        if rc != 0:
            raise SandboxError("copia dello screenshot fallita: " + _clip(out))
        self._log("screenshot", str(dest), "ok")
        return dest
