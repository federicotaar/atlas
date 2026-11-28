# Connettori esterni

Instinctt si collega a servizi esterni con **un'unica interfaccia** (`backend/app/connectors/`).
Ogni servizio dichiara le sue azioni; quelle di **lettura** passano dallo strumento
`connector_read`, quelle di **scrittura** da `connector_write`, che chiede **sempre la tua
conferma**, anche in modalita' yolo. Solo piani gratuiti: nessun servizio a pagamento viene usato.

## Stato (provato solo con risposte simulate, nessun account reale collegato)

| Servizio | Variabile nel `.env` | Lettura | Scrittura (con conferma) |
| --- | --- | --- | --- |
| GitHub | `ATLAS_GITHUB_TOKEN` (token personale) | issue e PR aperte di un repo | commento su issue/PR |
| Home Assistant | `ATLAS_HOMEASSISTANT_TOKEN` (token a lunga durata) e `ATLAS_HOMEASSISTANT_URL` (default `http://homeassistant.local:8123`) | stati delle entita' | chiamata di un servizio (es. `light.turn_on`) |
| Slack | `ATLAS_SLACK_TOKEN` (bot token) | canali, ultimi messaggi | pubblicare un messaggio |
| Notion | `ATLAS_NOTION_TOKEN` (integrazione interna) | ricerca nelle pagine condivise con l'integrazione | commento su una pagina |
| Linear | `ATLAS_LINEAR_TOKEN` (chiave personale) | ultime issue | commento su una issue |
| Google | `ATLAS_GOOGLE_TOKEN` (access token OAuth, dura circa 1 ora) oppure `ATLAS_GOOGLE_CLIENT_ID` + `ATLAS_GOOGLE_CLIENT_SECRET` + `ATLAS_GOOGLE_REFRESH_TOKEN` (rinnovo automatico) | Calendar (prossimi eventi), Drive (ricerca per nome), Docs (testo), Sheets (intervalli), Tasks, Classroom (corsi e compiti) | creare un evento di Calendar, aggiungere un'attivita' in Tasks |
| Discord | `ATLAS_DISCORD_TOKEN` (bot token del tuo bot) | canali di un server, ultimi messaggi | scrivere un messaggio |
| Spotify | `ATLAS_SPOTIFY_TOKEN` (access token) | brano in riproduzione, brani piu' ascoltati | pausa (serve Spotify Premium) |
| Dropbox | `ATLAS_DROPBOX_TOKEN` (token della tua app) | elenco cartelle, ricerca per nome | creare una cartella |

### Google: come collegarlo (gratis, solo tu)

Crea un progetto nella Google Cloud Console, abilita le API che ti servono (Calendar, Drive, Docs, Sheets, Tasks, Classroom), crea un client OAuth e lascia l'app in modalita' test con te come utente di prova: niente verifica, nessun costo. In modalita' test il refresh token scade dopo 7 giorni e va rifatto. Gmail non e' incluso. Keep e Foto non sono fattibili (vedi README).

I nomi delle variabili iniziano con `ATLAS_` di proposito (compatibilita' con le installazioni esistenti).
I token stanno solo nel `.env` locale: non finiscono nel codice, nei log o nelle risposte.
Il testo letto da un servizio entra nel contesto del provider attivo: con un provider cloud esce dal PC.

## Aggiungere un servizio

1. Crea `backend/app/connectors/<nome>.py` con una sottoclasse di `Connector`: `name`, `label`,
   `token_env`, il dizionario `actions` (con `write=True` per ogni azione che modifica qualcosa) e `_run`.
2. Registrala in `registry.py`.
3. Scrivi i test con un trasporto HTTP simulato (vedi `backend/tests/test_connectors.py`).

Gli argomenti che finiscono in un percorso (repo, entity_id, ...) vanno validati con `Connector.check`.

## Non ancora fatto

Controllo del browser (Playwright) e file fuori dal workspace nelle cartelle che autorizzi: vedi l'elenco "In arrivo" nel README. La verifica reale con account veri di tutti i connettori richiede il tuo via libera.
