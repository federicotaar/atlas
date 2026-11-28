# Modo admin, visione e computer isolato

Tre funzioni opzionali di Instinctt. **Tutte spente di default**, si accendono solo da CLI o dalla chat web (pannello ingranaggio, "Controlli"), mai da Telegram, WhatsApp o altri canali remoti. Spegnerle funziona da qualsiasi canale.

> **Stato onesto:** testate solo con simulazioni (finto Docker, finto Ollama, finta shell). Mai eseguite su un PC reale, mai costruita l'immagine Docker, i backend di screenshot non sono verificati; la lettura degli screenshot del browser e del desktop isolato e' provata solo con un modello vision simulato (la precisione di qwen2.5vl:3b nel trovare dove cliccare e' non verificata). Se qualcosa non va sul tuo PC, e' un bug da segnalare.

## 1. Modo admin (`/admin on`)

Permette all'agente di fare cose da amministratore sul PC vero: shell completa, pacchetti, file di sistema, servizi, processi.

**Rischi reali.** Un comando sbagliato puo' rompere il sistema o cancellare dati. Il modello puo' sbagliare. Per questo:

- Spento all'avvio. Si accende solo da CLI/web, e ad ogni riavvio e' di nuovo spento.
- Ogni azione viene mostrata e chiede conferma, anche in modalita' yolo.
- `/admin yolo on`: salta le conferme solo per la sessione corrente. Restano negati i comandi catastrofici, i dischi protetti e "scarica ed esegui".
- Lista nera fissa: `rm -rf /` e simili, formattazione, `dd` verso dischi, partizionamento, fork bomb.
- **Il disco da 1 TB non si tocca**: viene rilevato (lsblk, 0,9-1,1 TB) e protetto; si possono aggiungere percorsi con `ATLAS_ADMIN_PROTECTED` (separati da `:`). Se non e' rilevato, il testo ti dice di impostarlo.
- Registro di tutte le azioni (`/admin log`) in `~/.instinctt/admin` (cambia con `ATLAS_ADMIN_DIR`).
- Le scritture di file fanno prima una copia di backup: `admin_rollback <id>` annulla. I comandi shell non hanno rollback.
- Gli strumenti non possono modificare lo strato di sicurezza ne' il registro.
- Kill switch: `/admin off`, da ovunque. I comandi girano con ambiente ripulito dai token `ATLAS_*`.
- Limite: la lista nera e' lessicale, non e' una sandbox. Non sostituisce la tua attenzione.

## 2. Visione

- Immagini: modello locale Ollama per default (`ATLAS_VISION_MODEL`, default `qwen2.5vl:3b`; `ollama pull qwen2.5vl:3b`). Se entri in 4 GB di VRAM non e' verificato.
- **Privacy:** le immagini restano sul PC. Vanno a un cloud (Gemini, OpenAI, Anthropic, OpenRouter, in quest'ordine) solo se imposti `ATLAS_VISION_CLOUD=1` **e** esiste una chiave. Ogni risposta dice dove e' stata elaborata.
- Schermo: `/vision screen on` (solo locale). Poi l'agente puo' chiedere una schermata, che ti viene mostrata come richiesta di conferma. Mai catture in background. Backend: screencapture, gnome-screenshot, grim, spectacle, scrot, import (non verificati).
- **Browser (Playwright):** l'azione `page_look` del connettore browser (o `look=1` su `page_text`) apre una pagina pubblica, fa uno screenshot e lo legge col modello vision, piu' il testo. Resta di sola lettura e con la stessa regola sugli indirizzi (solo siti pubblici, anche nei redirect). Serve `ATLAS_BROWSER=1`.
- **Desktop del computer isolato:** `sandbox_screenshot` guarda lo schermo virtuale; `sandbox_gui` (click, testo, tasti con xdotool) dopo ogni azione fa da solo uno screenshot e lo descrive, cosi' l'agente vede l'effetto e decide il passo dopo (`look=false` per saltarlo). Le coordinate che un modello vision stima sono approssimate: l'agente verifica dopo il click. Attivo solo con `/sandbox on`.
- Niente webcam: non c'e' e non e' prevista.

## 3. Computer isolato (`/sandbox on`)

Un contenitore Docker (Ubuntu, Xvfb, fluxbox, Chromium con Playwright) con file e volume suoi (`instinctt-sandbox-data`). Non vede i tuoi file, a meno che li monti con `ATLAS_SANDBOX_MOUNTS=/percorso:/work[:rw]` (sola lettura di default; home, radice, socket Docker, chiavi e aree protette sono rifiutati).

- **Prerequisito:** Docker installato (`sudo apt install docker.io`). Senza, `/sandbox status` lo dice.
- Limiti: `ATLAS_SANDBOX_MEMORY` (2g), `ATLAS_SANDBOX_CPUS` (2), 1024 processi, no-new-privileges.
- Rete: `/sandbox network on|off`.
- Senza schermo (headless). Viewer noVNC in sola lettura su `127.0.0.1:6080`: `/sandbox viewer on`, default spento.
- Dentro il contenitore l'agente e' root senza conferme (tutte le azioni nel registro `sandbox-log.jsonl`). L'agente vede il desktop con screenshot.
- `/sandbox reset` ricrea il contenitore, `/sandbox wipe` cancella anche il volume.
- Non e' una macchina virtuale: un contenitore Docker e' un isolamento forte ma non assoluto.
