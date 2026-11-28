# Architettura (fase 0)

```
UTENTE (CLI / chat React / API)
        |
   Instinctt Core (POST /ask)
        |  1. classifica (question | new_info | action_request | analysis)
        |  2. recupera memorie (retrieval ibrido)
        |  3. risponde citando, oppure "Non lo so"
        v
 Memory Engine ---- Model Router (embed/generate)
        |                |-- LocalHash (offline, default)
        |                |-- Ollama (opzionale)
        v
 PostgreSQL 16 + pgvector
 (users, sources, projects, events append-only, memories, action_logs)
```

## Recupero ibrido

Punteggio finale = `w_semantic*semantico + w_text*testuale + w_recency*recenza + w_confidence*confidenza`

- **semantico**: `1 - cosine_distance` (pgvector `<=>`)

### Backend SQLite (desktop standalone)

In modalita' desktop (`ATLAS_DATABASE_URL=sqlite:///...`) lo stesso codice gira su
SQLite con [sqlite-vec](https://alexgarcia.xyz/sqlite-vec/) e FTS5, senza Alembic e
senza servizi esterni: lo schema viene creato all'avvio (`create_all` + tabella ombra
vec0 `memory_vec` + FTS5 `memories_fts`). La ricerca ibrida usa la stessa combinazione
di pesi; differenze rispetto a Postgres:

- KNN su vec0 con la stessa soglia di pertinenza (distanza coseno < 0.9);
- FTS5 `bm25()` al posto di `ts_rank`: punteggio normalizzato come
  `min(1, -bm25/5)` (scelta euristica documentata, non calibrata su dati reali);
- gli embedding restano nella colonna `memories.embedding` come JSON (fonte per
  ricostruire gli indici); la ricerca legge solo vec0/FTS5;
- UUID salvati come hex a 32 caratteri (le query raw in `sqlite_store.py` usano
  `.hex`, fuori dal type layer di SQLAlchemy).
- **testuale**: `ts_rank` di PostgreSQL (config `simple`), normalizzato con
  `min(1, rank*4)`: su frasi brevi il rank grezzo è piccolo (tipicamente
  < 0.25); il fattore 4 porta una corrispondenza piena vicino a 1. Costante
  empirica da calibrare sul benchmark (vedi `scripts/benchmark.py`).
- **recenza**: decadimento esponenziale con emivita configurabile (default 30g)
- **confidenza**: valore 0..1 memorizzato

La **rilevanza** (`w_semantic + w_text`, senza prior di qualità) guida il gate
«Non lo so»: se nessun risultato supera `ATLAS_ASK_MIN_RELEVANCE` (default
0.12), il sistema risponde «Non lo so». Recenza e confidenza riordinano ma non
possono mai rendere "pertinente" una memoria che non c'entra.

I pesi sono configurabili via env (`ATLAS_W_*`).

## Sostituzione, non sovrascrittura

Quando un'informazione cambia si crea una nuova memoria e la vecchia riceve
`superseded_by`. Le memorie sostituite escono dal recupero normale ma restano
nel database: sono la base della Time Machine (fase 5).

## Eventi append-only

Nessun endpoint di update/delete su `/events`. La cancellazione esiste solo
come diritto all'oblio completo (`DELETE /me`).

## Model Router

`embed()` e `generate()` con provider intercambiabili:

| Provider | Uso | Costo | Note |
|---|---|---|---|
| `local` / `extractive` | default | 0 | deterministico, offline, qualità lessicale |
| `ollama` | opzionale | 0 (locale) | richiede Ollama con i modelli scaricati |

Se Ollama non risponde, il router fa fallback sui provider locali e lo
registra in `action_logs` (modello, durata, token stimati, costo).

## Isolamento utenti

Ogni query filtra per `user_id`. `tests/test_isolation.py` verifica che
l'utente B non possa leggere, cercare, citare, sostituire o esportare dati
dell'utente A.

## Fase 1

- **Contraddizioni** (`app/services/contradictions.py`): euristica conservativa.
  Due memorie attive sono possibili contraddizioni se condividono >= 2 parole
  di contenuto (soggetto) ma assegnano valori disgiunti nella stessa categoria
  (numeri, giorni della settimana, mesi). Le proposte compaiono in
  `possible_contradictions` alla scrittura e nella vista
  `GET /memories/contradictions`. La risoluzione è sempre dell'utente, via
  sostituzione (`supersedes`).
- **Knowledge Graph** (`app/services/entities.py`, router `/graph/*`): tabelle
  `entities` e `relationships` con stato `pending|confirmed|rejected`.
  L'estrazione da testo è rule-based (nomi capitalizzati, pochi pattern
  relazionali espliciti) e crea solo proposte: niente scrittura diretta nel
  grafo. Conferma/rifiuto via API. `GET /graph/project-links` elenca i
  collegamenti confermati che coinvolgono progetti.
- **Conversazioni** (`conversations`, `messages`): ogni `/ask` salva il turno
  utente e la risposta; il client può continuare una conversazione passando
  `conversation_id`.
- **Orchestratore** (`app/services/orchestrator.py`): punto unico del flusso
  /ask (classifica -> memoria/stato progetto/rifiuto azione -> persistenza
  turno). Gli agenti di fase 2 si agganceranno qui.
- **Stato progetto**: classificatore riconosce "a che punto sono con ...";
  la risposta elenca solo eventi e date realmente registrati.

## Fase 2

- **Agenti** (`app/agents/`): Researcher (recupero memorie via Retrieval ibrido),
  Planner (scomposizione dell'obiettivo in attivita ordinate), Critic
  (verifica appoggio delle attivita sui fatti; segnala empty_plan e
  unsourced_claim). Messaggi Pydantic in `app/agents/schemas.py`.
- **Limiti**: MAX_STEPS=3, TIMEOUT_S=20, costo sempre 0 (tutto locale).
- **Registro**: tabella `agent_runs` (input/output JSONB, passi, durata, costo,
  esito) esposta via `GET /agents/runs`.
- Pipeline via `POST /agents/run` {"goal": "..."}; il Critic decide
  l'approvazione finale.

## Fase 3

- **Prediction Engine** (`app/services/predictions.py`, router
  `/predictions`): registro di previsioni con stima a intervallo
  (low/central/high), unita, probabilita dichiarata, assunzioni, dati usati
  e fattori di rischio. La stima automatica deriva dalla velocita storica di
  completamento delle attivita (`kind=task` sostituite, alla data evento):
  settimane necessarie = attivita aperte / completamenti a settimana. Con
  meno di 2 settimane di osservazioni la stima viene RIFIUTATA
  (`status=refused`) invece di inventare un numero.
- **Verifica** (`POST /predictions/{id}/verify`): alla scadenza si registra
  l'esito reale; il sistema calcola errore (|esito - centrale|) e Brier
  ((prob - esito_binario)^2). Una previsione gia verificata o rifiutata non
  puo essere riverificata (409).
- **Metriche** (`GET /predictions/metrics`): conteggio, MAE, Brier medio e
  curva di calibrazione a bucket (prob dichiarata vs frequenza reale) per
  mostrare l'accuratezza storica.

### Fase 5 - Time Machine e dashboard

- **Time Machine** (`app/services/timemachine.py`, router `/timemachine`):
  gli eventi sono append-only, quindi lo stato a una data si ricostruisce
  filtrando per data di registrazione. `memories_as_of` tiene conto delle
  sostituzioni: una memoria sostituita resta attiva fino al `recorded_at`
  della memoria che la sostituisce. `find_gaps` divide l'intervallo in
  bucket (giornalieri fino a 62 giorni, settimanali oltre) ed elenca i
  bucket consecutivi senza eventi: le lacune sono dati, non si riempiono.
  Obiettivi abbandonati = progetti attivi senza eventi da N giorni o con
  data obiettivo passata. Attivita ricorrenti = tipi di evento con almeno N
  occorrenze, con cadenza media e coefficiente di variazione.
- **Dashboard** (`app/services/dashboard.py`, router `/dashboard` + pannello
  React `components/Dashboard.tsx`): aggrega progetti, scadenze, eventi
  recenti, previsioni, agenti, connettori, memorie importanti e richieste di
  autorizzazione. Regola d'uscita della fase: ogni elemento espone
  `derived_from` con gli id sorgente; il frontend li mostra espandendo
  "Da quali dati deriva".
