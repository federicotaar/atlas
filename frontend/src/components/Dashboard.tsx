/** Dashboard (fase 5, spec 5I): ogni elemento mostra da quali dati deriva. */
import { useEffect, useState } from "react";
import { api, apiBase, type DashboardData } from "../api";
import TelegramCard from "./TelegramCard";
import WhatsAppCard from "./WhatsAppCard";
import PairingCard from "./PairingCard";
import MigrationCard from "./MigrationCard";

function Provenance({ data }: { data: Record<string, unknown> }) {
  return (
    <details className="prov">
      <summary>Da quali dati deriva</summary>
      <ul>
        {Object.entries(data).map(([k, v]) => (
          <li key={k}>
            <code>{k}</code>: {v === null ? <em>nessuno</em> : String(v)}
          </li>
        ))}
      </ul>
    </details>
  );
}

const ICONS: Record<string, string> = {
  Progetti: "M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z",
  Attività: "M8 2v4M16 2v4M3 9h18M5 4h14a2 2 0 012 2v13a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2z",
  Previsioni: "M3 17l6-6 4 4 8-8M15 7h6v6",
  Eventi: "M13 2L4 14h7l-1 8 9-12h-7l1-8z",
  Agenti: "M12 8V4M8 4h8M5 8h14a2 2 0 012 2v7a2 2 0 01-2 2H5a2 2 0 01-2-2v-7a2 2 0 012-2zM9 13v2M15 13v2",
  Agente: "M21 12a8 8 0 01-11.6 7.1L3 21l1.9-6.4A8 8 0 1121 12z",
  Telegram: "M22 3L2 11l7 2.5L11 21l3.5-5 5 3.5L22 3z",
  WhatsApp: "M21 12a8 8 0 01-11.6 7.1L3 21l1.9-6.4A8 8 0 1121 12z",
  Automazioni: "M12 6v6l4 2M12 3a9 9 0 100 18 9 9 0 000-18z",
  Memorie: "M12 3a6 6 0 00-3.5 10.9V17h7v-3.1A6 6 0 0012 3zM9.5 20h5",
  Richieste: "M12 3l8 4v5c0 4.5-3.2 7.8-8 9-4.8-1.2-8-4.5-8-9V7l8-4z",
};
const WIDE = ["Eventi", "Memorie", "Agente", "Agenti", "Previsioni", "Automazioni", "Richieste di aut"];

export function PanelIcon({ title }: { title: string }) {
  const key = Object.keys(ICONS).find((k) => title.startsWith(k));
  const d = ICONS[key ?? "Richieste"];
  return (
    <span className="panel-ico">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>
    </span>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const wide = WIDE.some((k) => title.startsWith(k));
  return (
    <section className={wide ? "panel wide" : "panel"}>
      <h3><PanelIcon title={title} />{title}</h3>
      {children}
    </section>
  );
}

export default function Dashboard({ onRelogin }: { onRelogin: () => void }) {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.dashboard().then(setData).catch((e) => setError(e instanceof Error ? e.message : "Errore"));
  }, []);

  if (error) return <div className="err">{error}</div>;
  if (!data) return <p>Caricamento...</p>;
  const p = data.panels;

  return (
    <div className="dashboard">
      <div className="dash-head">
      <h2 className="dash-title">Panoramica</h2>
      <p className="muted">Generata il {new Date(data.generated_at).toLocaleString("it-IT")}.{" "}
        {data.provenance_rule}</p>
      </div>

      <div className="dashboard-grid">
      <Section title={`Progetti (${p.projects.length})`}>
        {p.projects.length === 0 && <p className="muted">Nessun progetto.</p>}
        {p.projects.map((pr) => (
          <div className="item" key={pr.project_id}>
            <strong>{pr.name}</strong> — {pr.status}
            {pr.target_date && <> (obiettivo: {pr.target_date})</>}
            <div className="muted">{pr.events_count} eventi
              {pr.last_event_at && <> — ultimo: {new Date(pr.last_event_at).toLocaleString("it-IT")}</>}</div>
            <Provenance data={pr.derived_from} />
          </div>
        ))}
      </Section>

      <Section title="Attività imminenti">
        {p.upcoming.predictions.map((pr) => (
          <div className="item" key={pr.id}>
            Previsione: {pr.question} (verifica: {new Date(pr.verify_at).toLocaleDateString("it-IT")})
            <Provenance data={pr.derived_from} />
          </div>
        ))}
        {p.upcoming.project_deadlines.map((d) => (
          <div className="item" key={d.project_id}>
            Scadenza progetto: {d.name} — {d.target_date}
            <Provenance data={d.derived_from} />
          </div>
        ))}
        {p.upcoming.predictions.length === 0 && p.upcoming.project_deadlines.length === 0 && (
          <p className="muted">Niente in scadenza.</p>
        )}
      </Section>

      <Section title={`Previsioni (aperte: ${p.predictions.open}, da verificare: ${p.predictions.due_now})`}>
        {p.predictions.due_items.map((pr) => (
          <div className="item" key={pr.id}>
            In scadenza: {pr.question}
            <Provenance data={pr.derived_from} />
          </div>
        ))}
        {p.predictions.metrics.count > 0 && (
          <div className="muted">
            Accuratezza storica: {p.predictions.metrics.count} verificate
            {p.predictions.metrics.mae !== null && <> — MAE {p.predictions.metrics.mae.toFixed(2)}</>}
          </div>
        )}
      </Section>

      <Section title="Eventi recenti">
        {p.recent_events.length === 0 && <p className="muted">Nessun evento.</p>}
        {p.recent_events.map((e) => (
          <div className="item" key={e.id}>
            <code>{e.type}</code> — {new Date(e.event_at).toLocaleString("it-IT")}
            <Provenance data={e.derived_from} />
          </div>
        ))}
      </Section>

      <Section title={`Agenti (attivi nelle ultime 24h: ${p.agents.active_last_24h})`}>
        {p.agents.last_runs.map((r) => (
          <div className="item" key={r.id}>
            {r.agent} — {r.status} ({new Date(r.created_at).toLocaleString("it-IT")})
            <Provenance data={r.derived_from} />
          </div>
        ))}
        {p.agents.last_runs.length === 0 && <p className="muted">Nessuna esecuzione.</p>}
      </Section>

      <Section title="Agente Instinctt">
        <div className="item">
          Chat locale con l'agente (provider, memoria, strumenti e conferme):
          stessa superficie della web UI, servita dal backend di questa
          installazione.
        </div>
        {/* Stessa finestra: target=_blank e' un no-op nel webview Tauri
            (provato dal click-through E2E in CI). La pagina agente offre
            "Indietro" (history.back) per tornare alla dashboard. */}
        <a className="ghost" href={`${apiBase()}/agent/`}>
          Apri l'agente
        </a>
      </Section>

      <TelegramCard />
      <WhatsAppCard />
      <PairingCard />
      <MigrationCard onRelogin={onRelogin} />

      <Section title="Automazioni">
        {p.automations.timezone && (
          <p className="muted">Fuso orario attivo: {p.automations.timezone}</p>
        )}
        {p.automations.agent_jobs.map((j) => (
          <div className="item" key={`job-${j.id}`}>
            Agente — {j.task}{" "}
            <span className="muted">
              ({j.kind === "cron" ? `ricorrente: ${j.schedule}` : `una volta: ${j.schedule}`}
              {j.paused ? ", in pausa" : ""}
              {j.next_fire && <> — prossima: {new Date(j.next_fire).toLocaleString("it-IT")}</>})
            </span>
            <Provenance data={j.derived_from} />
          </div>
        ))}
        {p.automations.connectors.map((c) => (
          <div className="item" key={c.id}>
            Connettore {c.kind} — {c.status} <span className="muted">(dati della versione precedente)</span>
            <Provenance data={c.derived_from} />
          </div>
        ))}
        {p.automations.agent_jobs.length === 0 && p.automations.connectors.length === 0 && (
          <p className="muted">Nessuna automazione. Chiedi all'agente di ricordarti qualcosa per crearne una.</p>
        )}
      </Section>

      <Section title="Memorie importanti">
        {p.important_memories.map((m) => (
          <div className="item" key={m.id}>
            {m.content} <span className="muted">({m.kind}, confidenza {m.confidence.toFixed(2)})</span>
            <Provenance data={m.derived_from} />
          </div>
        ))}
        {p.important_memories.length === 0 && <p className="muted">Nessuna memoria ad alta confidenza.</p>}
      </Section>

      <Section title="Richieste di autorizzazione">
        {p.authorization_requests.pending_connectors.map((c) => (
          <div className="item" key={c.id}>
            Connettore {c.kind} in attesa di autorizzazione
            <Provenance data={c.derived_from} />
          </div>
        ))}
        {p.authorization_requests.pending_confirm_actions.map((a) => (
          <div className="item" key={a.id}>
            Azione {a.kind} (livello {a.level}) in attesa di conferma
            <Provenance data={a.derived_from} />
          </div>
        ))}
        {p.authorization_requests.pending_connectors.length === 0 &&
          p.authorization_requests.pending_confirm_actions.length === 0 && (
          <p className="muted">Nessuna richiesta in sospeso.</p>
        )}
      </Section>
      </div>
    </div>
  );
}
