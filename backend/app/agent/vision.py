"""Visione di Instinctt: capire immagini e (a richiesta) lo schermo.

PRIVACY: di default ogni immagine resta sul PC. Il lavoro lo fa un modello
vision LOCALE di Ollama (ATLAS_VISION_MODEL, default qwen2.5vl:3b, circa 3 GB:
sta in 4 GB di VRAM; scaricalo con `ollama pull qwen2.5vl:3b`). Verso un
provider cloud (Gemini, OpenAI, Anthropic, OpenRouter) l'immagine esce dal PC
SOLO se Fred accende ATLAS_VISION_CLOUD=1 e la chiave del provider esiste; ogni
risposta dichiara dove e' stata elaborata.

Schermo: `capture_screen` esiste ma lo strumento che lo usa si attiva solo con
l'interruttore di Fred (/vision screen on); mai catture in background.
Webcam: non presente (previsto piu' avanti).
"""
from __future__ import annotations

import base64
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

MAX_IMAGE_BYTES = 8 * 1024 * 1024
DEFAULT_LOCAL_MODEL = "qwen2.5vl:3b"
DEFAULT_PROMPT = "Descrivi cosa si vede in modo preciso e conciso, in italiano. Trascrivi il testo leggibile."
CLOUD_ORDER = ("gemini", "openai", "anthropic", "openrouter")

Post = Callable[[str, dict, dict, int], tuple[int, Any]]


class VisionError(Exception):
    pass


@dataclass(frozen=True)
class VisionResult:
    text: str
    provider: str
    model: str
    local: bool

    def render(self) -> str:
        where = "in locale sul tuo PC" if self.local else f"nel cloud ({self.provider}): l'immagine e' uscita dal PC"
        return f"{self.text}\n[descrizione di {self.model}, elaborata {where}]"


def sniff_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    raise VisionError("formato non riconosciuto (servono PNG, JPEG, WebP o GIF)")


def _httpx_post(url: str, headers: dict, payload: dict, timeout: int) -> tuple[int, Any]:
    import httpx
    r = httpx.post(url, headers=headers, json=payload, timeout=timeout)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {"testo": r.text[:500]}


def load_registry(env: dict[str, str] | None = None):
    """Registro provider dal config/providers.yaml (None se non trovato)."""
    from ..providers.registry import ProviderRegistry
    e = os.environ if env is None else env
    cands = [e.get("ATLAS_PROVIDERS_FILE"),
             str(Path(__file__).resolve().parents[3] / "config" / "providers.yaml")]
    for c in cands:
        if c and Path(c).is_file():
            try:
                return ProviderRegistry.from_file(c, env=dict(e))
            except Exception:  # noqa: BLE001 - config rotta: solo locale
                return None
    return None


def _local(data_b64: str, prompt: str, base: str, model: str, post: Post) -> VisionResult:
    status, body = post(f"{base.rstrip('/')}/api/chat", {}, {
        "model": model, "stream": False,
        "messages": [{"role": "user", "content": prompt, "images": [data_b64]}]}, 180)
    if status == 404:
        raise VisionError(f"modello {model} non scaricato: `ollama pull {model}`")
    if status >= 400:
        raise VisionError(f"Ollama locale: errore HTTP {status}")
    text = ((body or {}).get("message") or {}).get("content", "").strip()
    if not text:
        raise VisionError("Ollama locale: risposta vuota")
    return VisionResult(text, "ollama_local", model, True)


def _cloud(name: str, spec, key: str, model: str, data_b64: str, mime: str,
           prompt: str, post: Post) -> VisionResult:
    base = spec.base_url.rstrip("/")
    if spec.type == "anthropic":
        status, body = post(f"{base}/v1/messages",
                            {"x-api-key": key, "anthropic-version": "2023-06-01"},
                            {"model": model, "max_tokens": 1024, "messages": [{
                                "role": "user", "content": [
                                    {"type": "image", "source": {"type": "base64",
                                                                  "media_type": mime, "data": data_b64}},
                                    {"type": "text", "text": prompt}]}]}, 90)
        text = "".join(b.get("text", "") for b in (body or {}).get("content", [])
                       if isinstance(b, dict))
    else:
        status, body = post(f"{base}/chat/completions", {"Authorization": f"Bearer {key}"},
                            {"model": model, "max_tokens": 1024, "messages": [{
                                "role": "user", "content": [
                                    {"type": "text", "text": prompt},
                                    {"type": "image_url",
                                     "image_url": {"url": f"data:{mime};base64,{data_b64}"}}]}]}, 90)
        choices = (body or {}).get("choices") or [{}]
        text = ((choices[0].get("message") or {}).get("content") or "")
    if status >= 400 or not str(text).strip():
        raise VisionError(f"{name}: errore HTTP {status}" if status >= 400 else f"{name}: risposta vuota")
    return VisionResult(str(text).strip(), name, model, False)


def describe_image(data: bytes, prompt: str = "", *, registry=None,
                   env: dict[str, str] | None = None, post: Post | None = None) -> VisionResult:
    e = os.environ if env is None else env
    if not data:
        raise VisionError("immagine vuota")
    if len(data) > MAX_IMAGE_BYTES:
        raise VisionError("immagine oltre 8 MB: riducila prima")
    mime = sniff_mime(data)
    b64 = base64.b64encode(data).decode()
    q = (prompt or DEFAULT_PROMPT)[:1000]
    p = post or _httpx_post
    reg = registry if registry is not None else load_registry(e)
    base = "http://localhost:11434"
    if reg is not None:
        try:
            base = reg.spec("ollama_local").base_url or base
        except Exception:  # noqa: BLE001
            pass
    model = (e.get("ATLAS_VISION_MODEL") or DEFAULT_LOCAL_MODEL).strip()
    errors: list[str] = []
    try:
        return _local(b64, q, base, model, p)
    except VisionError as exc:
        errors.append(str(exc))
    except Exception as exc:  # noqa: BLE001 - rete: Ollama spento
        errors.append(f"Ollama locale non raggiungibile ({type(exc).__name__})")
    if (e.get("ATLAS_VISION_CLOUD") or "").strip() == "1" and reg is not None:
        for name in CLOUD_ORDER:
            try:
                spec = reg.spec(name)
            except Exception:  # noqa: BLE001
                continue
            key = e.get(spec.api_key_env, "") if spec.api_key_env else ""
            if not key:
                continue
            try:
                return _cloud(name, spec, key, reg.current_model(name), b64, mime, q, p)
            except VisionError as exc:
                errors.append(str(exc))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: non raggiungibile ({type(exc).__name__})")
        raise VisionError("nessun modello vision ha risposto: " + "; ".join(errors))
    raise VisionError("; ".join(errors) + ". Il cloud per le immagini e' spento "
                      "(ATLAS_VISION_CLOUD=1 + una chiave) e le immagini restano sul PC.")


# --- schermo --------------------------------------------------------------------

_SCREEN_CMDS = (
    ("screencapture", ["screencapture", "-x", "{f}"]),
    ("gnome-screenshot", ["gnome-screenshot", "-f", "{f}"]),
    ("grim", ["grim", "{f}"]),
    ("spectacle", ["spectacle", "-b", "-n", "-o", "{f}"]),
    ("scrot", ["scrot", "-o", "{f}"]),
    ("import", ["import", "-window", "root", "{f}"]),
)


def capture_screen(dest_dir: Path,
                   runner: Callable[[list[str]], int] | None = None,
                   which: Callable[[str], str | None] | None = None) -> Path:
    """Una sola schermata, su richiesta. Prova gli strumenti di sistema."""
    import shutil
    which = which or shutil.which
    run = runner or (lambda argv: subprocess.run(argv, capture_output=True, timeout=30,
                                                 stdin=subprocess.DEVNULL).returncode)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"schermo-{time.strftime('%Y%m%d-%H%M%S')}.png"
    for exe, argv in _SCREEN_CMDS:
        if which(exe) is None:
            continue
        try:
            rc = run([a.replace("{f}", str(dest)) for a in argv])
        except (OSError, subprocess.SubprocessError):
            continue
        if rc == 0 and dest.exists() and dest.stat().st_size > 0:
            return dest
    raise VisionError("nessuno strumento di screenshot disponibile o funzionante "
                      "(Ubuntu: `sudo apt install gnome-screenshot` o `scrot`; "
                      "su Wayland serve gnome-screenshot o grim)")


# --- webcam ---------------------------------------------------------------------

_CAMERA_CMDS = (
    ("imagesnap", ["imagesnap", "-q", "{f}"]),
    ("fswebcam", ["fswebcam", "-q", "--no-banner", "-r", "1280x720", "{f}"]),
    ("ffmpeg", ["ffmpeg", "-loglevel", "error", "-y", "-f", "v4l2", "-i", "/dev/video0",
                "-frames:v", "1", "{f}"]),
)


def capture_camera(dest_dir: Path,
                   runner: Callable[[list[str]], int] | None = None,
                   which: Callable[[str], str | None] | None = None) -> Path:
    """UN solo fotogramma dalla webcam, su richiesta. Nessuna registrazione continua."""
    import shutil
    which = which or shutil.which
    run = runner or (lambda argv: subprocess.run(argv, capture_output=True, timeout=30,
                                                 stdin=subprocess.DEVNULL).returncode)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "webcam-ultimo.jpg"     # un solo file, sovrascritto ad ogni scatto
    for exe, argv in _CAMERA_CMDS:
        if which(exe) is None:
            continue
        dest.unlink(missing_ok=True)
        try:
            rc = run([a.replace("{f}", str(dest)) for a in argv])
        except (OSError, subprocess.SubprocessError):
            continue
        if rc == 0 and dest.exists() and dest.stat().st_size > 0:
            return dest
    raise VisionError("nessuna webcam utilizzabile (Ubuntu: `sudo apt install fswebcam`; "
                      "macOS: `brew install imagesnap`; controlla che nessun'altra app la usi)")
