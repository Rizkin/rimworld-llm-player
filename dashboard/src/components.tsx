import type { ReactNode } from "react";
import {
  concernSummary,
  controlSummary,
  DECK_LAMPS,
  deckLamps,
  dialogSummary,
  emptyActionsMessage,
  emptyAlertsMessage,
  emptyIntelligence,
  healthLabel,
  lampHint,
  layersFrom,
  metricOrUnknown,
  num,
  observerLine,
  ownerForConcern,
  pawnRisks,
  pct,
  planSummary,
  priorityBand,
  ragSummary,
  responseLabel,
  seriesSummary,
  severityWord,
  aiChainFrom,
} from "./model";
import type { AlertRow, Colonist, Concern, DashState, DialogPanel, LayerView, TimelineRow } from "./types";

export function StatusPill({
  tone = "cyan",
  children,
  title,
}: {
  tone?: string;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span className={`pill tone-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const word = severityWord(severity);
  return (
    <span className={`badge sev-${word}`} title={`Severity ${word}`}>
      {word}
    </span>
  );
}

export function GlowCard({
  kicker,
  title,
  summary,
  children,
  testId,
  quiet = false,
  emphasis = false,
}: {
  kicker: string;
  title: string;
  summary?: string;
  children?: ReactNode;
  testId: string;
  quiet?: boolean;
  emphasis?: boolean;
}) {
  const kind = ["glow-card", quiet ? "quiet" : "", emphasis ? "emphasis" : ""].filter(Boolean).join(" ");
  return (
    <section className={kind} data-card={testId}>
      <span className="micro">{kicker}</span>
      <h2>{title}</h2>
      {summary ? <p className="summary">{summary}</p> : null}
      {children}
    </section>
  );
}

export function SeverityRail({ state }: { state: DashState }) {
  const panel = state.alert_panel;
  const lit = new Set(deckLamps(state));
  const alertLine =
    panel && !panel.clear
      ? `CRITICAL ${panel.critical_count}  WARNING ${panel.warning_count}  WATCH ${panel.watch_count}`
      : "ALERTS CLEAR";
  return (
    <div className="lamp-rail" role="status" aria-label="Run severity">
      {DECK_LAMPS.map((lamp) => {
        const on = lit.has(lamp);
        return (
          <span key={lamp} className="lamp" data-lamp={lamp} data-lit={on ? "true" : "false"} title={lampHint(state, lamp, on)}>
            {lamp}
          </span>
        );
      })}
      <span className="lamp-note" data-testid="alert-counts">
        {alertLine}
      </span>
      {lit.size === 0 ? <span className="lamp-note">Severity unknown</span> : null}
    </div>
  );
}

export function MetricTile({ label, value, hint, tone = "blue" }: { label: string; value: string; hint: string; tone?: string }) {
  return (
    <div className="metric" title={hint}>
      <span className="micro">{label}</span>
      <strong className={`tone-${tone}`}>{value}</strong>
      <span className="dim">{hint}</span>
    </div>
  );
}

export function ConcernList({ concerns }: { concerns: Concern[] }) {
  if (concerns.length === 0) return <p className="dim">None active. Resolved concerns are not stored as a separate history.</p>;
  const ranked = [...concerns].sort((a, b) => priorityBand(a.severity).localeCompare(priorityBand(b.severity)));
  return (
    <div>
      {ranked.map((item) => {
        const band = priorityBand(item.severity);
        return (
          <article key={item.key} className={`concern ${band}`} title={item.summary}>
            <span className="band">{band}</span>
            <div>
              <header>
                <strong>{item.title}</strong>
                <SeverityBadge severity={item.severity} />
              </header>
              <p>{item.summary}</p>
              <p className="dim">
                {ownerForConcern(item)} · first seen tick {item.first_seen_tick} · active
                {item.controller_response ? ` · ${item.controller_response}` : ""}
              </p>
            </div>
          </article>
        );
      })}
    </div>
  );
}

export function AlertStack({ alerts, state }: { alerts: AlertRow[]; state?: DashState }) {
  if (alerts.length === 0) {
    return <p className="dim">{state ? emptyAlertsMessage(state) : "No alerts in the ledger."}</p>;
  }
  const ordered = [...alerts].sort((a, b) => {
    const sev = (item: AlertRow) => item.severity_value ?? severityRank(item.severity || item.priority);
    if (Number(b.active) !== Number(a.active)) return Number(b.active) - Number(a.active);
    if (sev(b) !== sev(a)) return sev(b) - sev(a);
    return a.opened_tick - b.opened_tick;
  });
  return (
    <div>
      {ordered.map((item) => (
        <article key={item.alert_key} className="alert-row">
          <div className="row">
            <strong>{item.label}</strong>
            <SeverityBadge severity={item.severity || item.priority} />
          </div>
          <p className="dim">
            {item.active ? "active" : "resolved"} · {item.category || item.normalized_kind || "ledger"} · origin{" "}
            {item.origin || item.source_type || item.normalized_kind || "ledger"} · response {responseLabel(item)} · tick{" "}
            {item.opened_tick}
            {item.cleared_tick !== null ? ` · cleared ${item.cleared_tick}` : ""}
          </p>
        </article>
      ))}
    </div>
  );
}

function severityRank(value: string): number {
  const word = severityWord(value);
  const order: Record<string, number> = {
    CRITICAL: 60,
    DANGER: 50,
    WARNING: 40,
    WATCH: 30,
    NOTICE: 20,
    INFO: 10,
  };
  return order[word] ?? 0;
}

export function LayerStatusCard({ layer }: { layer: LayerView }) {
  return (
    <article className={layer.active ? `layer active tone-${layer.tone}` : `layer tone-${layer.tone}`} title={layer.detail}>
      <div className="layer-main">
        <strong>
          <i className="pip" aria-hidden="true" />
          {layer.name}
        </strong>
        <p>{layer.detail}</p>
        <p className="dim">
          {layer.status} · next review {layer.nextReview} · {layer.actionClass}
          {layer.active ? " · active owner" : ""}
        </p>
      </div>
      <StatusPill tone={layer.tone}>{layer.actionClass}</StatusPill>
    </article>
  );
}

export function AiChainCard({ state }: { state: DashState }) {
  const steps = aiChainFrom(state);
  return (
    <GlowCard
      kicker="AI handoff"
      title="Grand → Commander → Needle → Reflex"
      summary="Plain ledger reading of the hierarchy. Omits model reasoning traces. Dashboard never calls RIMAPI."
      testId="ai-chain"
    >
      <div className="ai-chain">
        {steps.map((step) => (
          <article key={step.id} className={`chain-step tone-${step.tone}`} data-chain={step.id}>
            <header className="row">
              <strong>{step.name}</strong>
              <StatusPill tone={step.tone}>{step.id}</StatusPill>
            </header>
            {step.sentences.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </article>
        ))}
      </div>
    </GlowCard>
  );
}

export function StrategySummaryCard({ state }: { state: DashState }) {
  const goals = state.doctrine.objectives.length > 0 ? state.doctrine.objectives : state.objectives.map((item) => item.title);
  return (
    <GlowCard kicker="Current plan" title={state.doctrine.present ? state.doctrine.title : state.strategy.title} summary={planSummary(state)} testId="plan">
      <p>
        <span className="micro">Goal</span>
        {state.doctrine.goal || state.epoch.goal || state.strategy.summary || "No goal recorded."}
      </p>
      <p>
        <span className="micro">20-day epoch</span>
        {state.epoch.present ? `${state.epoch.title}. ${state.epoch.summary}` : state.epoch.summary}
      </p>
      <p>
        <span className="micro">Needle focus</span>
        {state.epoch.needle_focus || "No Needle focus is stored on the epoch."}
      </p>
      <ConstraintList label="Constraints" items={[...state.doctrine.constraints, ...state.epoch.constraints]} />
      <ConstraintList label="Objectives" items={goals} />
    </GlowCard>
  );
}

function ConstraintList({ label, items }: { label: string; items: string[] }) {
  if (items.length === 0) return <p className="dim">{label}: none recorded.</p>;
  return (
    <div>
      <span className="micro">{label}</span>
      <ul className="list">
        {items.slice(0, 6).map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

export function TimelineFeed({
  rows,
  empty = "No decisions, actions, alerts, or saves on the timeline.",
}: {
  rows: TimelineRow[];
  empty?: string;
}) {
  if (rows.length === 0) return <p className="dim">{empty}</p>;
  return (
    <div>
      {rows.map((item) => (
        <article key={item.event_id} className="feed-row">
          <div className="row">
            <span>
              tick {item.game_tick} · {item.category}
            </span>
            <SeverityBadge severity={item.severity} />
          </div>
          <strong>{item.title}</strong>
          <p className="dim">
            {item.actor || (item.category === "alert" ? "colony" : item.category === "save" ? "lifecycle" : "controller")} · {item.summary || "No message."}
            {item.wall_time ? ` · ${item.wall_time}` : ""}
          </p>
        </article>
      ))}
    </div>
  );
}

export function ColonistCard({ pawn }: { pawn: Colonist }) {
  const roles = [...pawn.role.primary_roles, ...(pawn.role.secondary_roles ?? [])];
  const risks = pawnRisks(pawn);
  return (
    <article className="pawn glow-card" data-colonist={pawn.pawn_id}>
      <div className="row">
        <strong>{pawn.name}</strong>
        {pawn.stale ? <span className="stale">stale</span> : <StatusPill tone="teal">live</StatusPill>}
      </div>
      <p>
        health {healthLabel(pawn)} · mood {pct(pawn.mood)} · hunger {pct(pawn.hunger)}
      </p>
      <p>
        drafted {pawn.drafted === null ? "unknown" : pawn.drafted ? "yes" : "no"} · combat {pawn.drafted ? "drafted" : "not drafted"} · job{" "}
        {pawn.current_job ?? "unknown"}
      </p>
      <div className="chips">
        {roles.length === 0 ? <span className="chip">no role yet</span> : roles.map((role) => <span key={role} className="chip">{role}</span>)}
      </div>
      <p className="dim">{pawn.skills.join(", ") || "skills unknown"}</p>
      <p className="dim">{pawn.traits.join(", ") || "traits unknown"}</p>
      <p className="dim">risks {risks.length ? risks.join(" · ") : "none flagged"}</p>
      {pawn.ownership ? (
        <p className={pawn.ownership.unusually_long ? "stale" : "dim"}>
          owner {pawn.ownership.owner} P{pawn.ownership.priority} age {pawn.ownership.age_ticks}
        </p>
      ) : (
        <p className="dim">no controller owner</p>
      )}
    </article>
  );
}

export function MiniTrendChart({
  label,
  values,
  summary,
  tone = "cyan",
}: {
  label: string;
  values: Array<number | null>;
  summary: string;
  tone?: string;
}) {
  const points = values.filter((value): value is number => value !== null && !Number.isNaN(value));
  const latest = points.length ? points[points.length - 1] : null;
  const slice = points.slice(-24);
  return (
    <figure className={`trend metric tone-${tone}`}>
      <figcaption>
        <span className="micro">{label}</span>
        <strong>{latest === null ? "not recorded" : latest.toFixed(1)}</strong>
      </figcaption>
      {slice.length === 0 ? <p className="dim">not recorded</p> : <Sparkline label={label} values={slice} title={summary} />}
      <p className="dim">{summary}</p>
    </figure>
  );
}

function Sparkline({ label, values, title }: { label: string; values: number[]; title: string }) {
  const width = 128;
  const height = 36;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(max - min, 0.001);
  const d = values
    .map((value, index) => {
      const x = values.length === 1 ? width / 2 : (index / (values.length - 1)) * width;
      const y = height - 3 - ((value - min) / span) * (height - 8);
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg className="sparkline" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${label} trend`}>
      <title>{title}</title>
      <path d={d} />
    </svg>
  );
}

export function BlockingDialogCard({ dialog }: { dialog: DialogPanel }) {
  const hot = dialog.instrumented && ["DETECTED", "RESOLVING", "ESCALATED", "FAILED_SAFE"].includes(dialog.status);
  return (
    <GlowCard kicker="Blocking dialogs" title={dialog.status.replaceAll("_", " ")} summary={dialogSummary(dialog)} testId="dialogs">
      <p>
        type {dialog.dialog_type ?? "—"} · class {dialog.dialog_class ?? "—"} · title {dialog.title ?? "—"}
      </p>
      <p className="dim">
        first seen {dialog.first_seen_tick ?? "—"} · retries {dialog.retries ?? "—"} · last action {dialog.last_action ?? "—"}
      </p>
      <StatusPill tone={hot ? "red" : dialog.instrumented ? "teal" : "amber"} title={dialog.note}>
        {dialog.instrumented ? "instrumented" : "not instrumented"}
      </StatusPill>
    </GlowCard>
  );
}

export function SystemHealthCard({ state }: { state: DashState }) {
  const age = state.game.snapshot_age_seconds;
  const liveStatus = state.controller.live_status || state.watchdog.live_status || state.run.badge;
  const recent = state.watchdog.recent_failures || [];
  const latest = state.metrics.samples.length ? state.metrics.samples[state.metrics.samples.length - 1] : null;
  const latencies = [latest?.grand_latency_ms, latest?.commander_latency_ms, latest?.needle_latency_ms].filter(
    (value): value is number => value !== null && value !== undefined && !Number.isNaN(value),
  );
  const latencyLine =
    latencies.length === 0
      ? "Last AI latency NOT_RECORDED"
      : `Last AI latency ms · Grand ${latest?.grand_latency_ms ?? "NOT_RECORDED"} · Commander ${latest?.commander_latency_ms ?? "NOT_RECORDED"} · Needle ${latest?.needle_latency_ms ?? "NOT_RECORDED"}`;
  const loopMs = state.metrics.controller_loop_ms_latest ?? latest?.controller_loop_ms ?? latest?.loop_duration_ms;
  const intelMs = state.metrics.intelligence_refresh_ms_latest ?? latest?.intelligence_refresh_ms;
  const health = state.data_health;
  return (
    <GlowCard kicker="System health" title={liveStatus} summary={observerLine(state)} testId="system" quiet>
      <p data-testid="strip-run-id">Run {state.run.run_id ?? "none"}</p>
      <p>Ledger {state.run.run_id ? "readable" : "empty"} · timeline {state.lifecycle.timeline_id ?? "—"}</p>
      <p>
        Data health {health?.status ?? "—"}
        {health?.note ? ` · ${health.note}` : ""}
      </p>
      <p data-testid="rag-modes">RAG {ragSummary(state.rag)}</p>
      <p>Snapshot {state.game.snapshot_stale ? "stale" : "fresh"}{age === null ? "" : ` · ${Math.round(age)}s`}</p>
      <p>Projection {state.generated_at || "—"}</p>
      <p>{latencyLine}</p>
      <p data-testid="controller-loop-ms">
        Controller loop {loopMs === null || loopMs === undefined ? "NOT_RECORDED" : `${loopMs} ms`}
      </p>
      <p data-testid="intelligence-refresh-ms">
        Intelligence refresh {intelMs === null || intelMs === undefined ? "NOT_RECORDED" : `${intelMs} ms`}
      </p>
      <p data-testid="needle-runtime">Needle {state.controller.needle_runtime ?? state.controller.planner_route}</p>
      <p data-testid="commander-layer">
        Commander {state.controller.commander_status ?? state.epoch.status ?? state.controller.epoch_phase ?? "—"}
      </p>
      <p data-testid="grand-layer">Grand {state.controller.grand_strategy_phase ?? state.doctrine.status ?? "—"}</p>
      <p data-testid="save-state">
        Save {state.lifecycle.last_verified_save ?? "—"} at tick {state.lifecycle.last_save_tick ?? "—"}
      </p>
      <p>Watchdog {state.watchdog.reason ?? "—"} · failures {state.watchdog.failure_count}</p>
      {recent.length > 0 ? (
        <div className="failure-list" data-testid="recent-failures">
          <p>Recent failures</p>
          {recent.slice(0, 8).map((item) => (
            <p key={item.failure_id} className="dim">
              {item.component ?? "unknown"} · {item.category}
              {item.fallback_used ? ` · fallback ${item.fallback_used}` : ""}
              {item.occurrence_count > 1 ? ` ×${item.occurrence_count}` : ""}
              {item.message ? ` — ${item.message}` : ""}
            </p>
          ))}
        </div>
      ) : null}
      <p className="dim">This page reads the controller ledger. It cannot draft, build, or call RIMAPI.</p>
    </GlowCard>
  );
}

export function ColonyStatusCard({ state }: { state: DashState }) {
  const mood = state.colonists.map((pawn) => pawn.mood).filter((value): value is number => value !== null);
  const moodValue = mood.length ? mood.reduce((sum, value) => sum + value, 0) / mood.length : null;
  const injured = state.colonists.filter((pawn) => pawn.bleeding || pawn.downed).length;
  const samples = state.metrics.samples;
  const latest = samples.length ? samples[samples.length - 1] : null;
  const powerValue = latest?.power_margin ?? null;
  const wealthValue = latest?.wealth ?? null;
  const medicineValue = latest?.medicine ?? state.game.medicine;
  return (
    <GlowCard kicker="Colony status" title="Colony" summary="" testId="colony">
      <p className="summary">{colonyLine(state)}</p>
      <div className="metric-grid">
        <MetricTile label="Population" value={state.game.population === null ? "NOT_RECORDED" : String(state.game.population)} hint="Living colonists in the snapshot" tone="blue" />
        <MetricTile label="Food days" value={num(state.game.food_days)} hint="Nutrition buffer in days" tone="teal" />
        <MetricTile label="Medicine" value={num(medicineValue, 0)} hint="Medicine count when recorded" tone="cyan" />
        <MetricTile
          label="Power"
          value={metricOrUnknown(powerValue, latest?.power_grid_status ?? null, 0)}
          hint="Power margin; NO_GRID / NOT_RECORDED when absent — never invent 0"
          tone="orange"
        />
        <MetricTile label="Mood" value={pct(moodValue)} hint="Average colonist mood, or unknown" tone="magenta" />
        <MetricTile label="Injury" value={String(injured)} hint="Colonists bleeding or downed" tone="red" />
        <MetricTile label="Threat" value={state.game.combat_phase ?? "NOT_RECORDED"} hint="Combat phase from the snapshot" tone="orange" />
        <MetricTile
          label="Wealth"
          value={metricOrUnknown(wealthValue, latest?.wealth_status ?? null, 0)}
          hint="Verified wealth; UNKNOWN / NOT_RECORDED when absent — 0 only when observed"
          tone="violet"
        />
        <MetricTile label="Temp risk" value={tempWord(state.game.outside_temperature)} hint="Cold at or below -5°C, heat at or above 40°C" tone="blue" />
      </div>
    </GlowCard>
  );
}

function colonyLine(state: DashState): string {
  if (!state.run.run_id) return "No colony snapshot is loaded. Metrics stay unknown until a run writes the ledger.";
  if (state.game.snapshot_stale) return "The colony snapshot is stale. Treat these figures as the last reading, not a live picture.";
  return `Population ${state.game.population ?? "unknown"}. Food buffer ${state.game.food_days === null ? "unknown" : `${state.game.food_days.toFixed(1)} days`}. Threat ${state.game.combat_phase ?? "unknown"}.`;
}

function tempWord(value: number | null): string {
  if (value === null) return "unknown";
  if (value <= -5) return "cold";
  if (value >= 40) return "heat";
  return "stable";
}

export function ObjectivesCard({ state }: { state: DashState }) {
  const recorded = state.objectives;
  const doctrineGoals = recorded.length === 0 ? state.doctrine.objectives : [];
  const empty = recorded.length === 0 && doctrineGoals.length === 0;
  return (
    <GlowCard
      kicker="Objectives"
      title="What the colony is trying to do"
      summary={empty ? "No objectives are stored for this run." : "Ledger objectives first. Doctrine goals appear only when the objective table is empty."}
      testId="objectives"
    >
      {empty ? <p className="dim">No objectives recorded.</p> : null}
      {recorded.map((item) => (
        <article key={item.objective_id} className="feed-row">
          <div className="row">
            <strong>{item.title}</strong>
            <span className="chip">{item.status || "unknown"}</span>
          </div>
          <p className="dim">
            {item.source || "ledger"} · priority {item.priority}
            {item.blocked_reason ? ` · blocked: ${item.blocked_reason}` : ""}
            {item.completion_description ? ` · ${item.completion_description}` : ""}
          </p>
        </article>
      ))}
      {doctrineGoals.map((item) => (
        <p key={item} className="dim">
          Doctrine goal · {item}
        </p>
      ))}
    </GlowCard>
  );
}

export function ActionFeed({ state }: { state: DashState }) {
  const rows = state.actions.slice(0, 8);
  return (
    <GlowCard kicker="Action feed" title="Semantic results" summary="Latest action results written to the ledger." testId="actions">
      {rows.length === 0 ? <p className="dim">{emptyActionsMessage(state)}</p> : null}
      {rows.map((item) => (
        <article key={item.intent_id} className="feed-row">
          <div className="row">
            <span>
              tick {item.game_tick ?? "—"} · {item.source ?? "controller"}
            </span>
            <span>{item.result}</span>
          </div>
          <strong>{item.kind}</strong>
          <p className="dim">{item.target || item.semantic || item.category || "no target"}</p>
        </article>
      ))}
    </GlowCard>
  );
}

export function HomeDeck({ state }: { state: DashState }) {
  const samples = state.metrics.samples;
  const risks = [...state.doctrine.risks, ...state.epoch.risks];
  return (
    <div className="layout">
      <div className="col">
        <ColonyStatusCard state={state} />
        <ObjectivesCard state={state} />
        <GlowCard kicker="Alerts" title="Incidents" summary={alertSummary(state)} testId="alerts">
          <AlertStack alerts={state.alerts} state={state} />
        </GlowCard>
      </div>
      <div className="col">
        <AiChainCard state={state} />
        <GlowCard kicker="AI control" title="Who is in command" summary={controlSummary(state)} testId="layers">
          {layersFrom(state).map((layer) => (
            <LayerStatusCard key={layer.id} layer={layer} />
          ))}
        </GlowCard>
        <GlowCard kicker="Timeline" title="Events" summary="Decisions, semantic actions, alerts, dialogs, saves, and lifecycle events from the ledger." testId="timeline">
          <div className="feed-scroll">
            <TimelineFeed rows={state.timeline.slice(0, 12)} />
          </div>
        </GlowCard>
        <StrategySummaryCard state={state} />
        <ActionFeed state={state} />
      </div>
      <div className="col">
        <GlowCard kicker="Active concerns" title="Concerns" summary={concernSummary(state.concerns)} testId="concerns" emphasis>
          <ConcernList concerns={state.concerns} />
        </GlowCard>
        <GlowCard kicker="Rationale" title="Why this plan" summary={state.strategy.rationale || "No short operational rationale is recorded for this run."} testId="rationale">
          <p className="dim">Trigger {state.strategy.review_trigger || state.planner.trigger || "—"}</p>
          <p className="dim">Result {state.planner.result ?? "—"}</p>
        </GlowCard>
        <GlowCard kicker="Doctrine" title={state.doctrine.title} summary={state.doctrine.summary} testId="doctrine">
          <p className="dim">{state.doctrine.personality ? `Personality ${state.doctrine.personality}` : "Personality not stored on the doctrine."}</p>
        </GlowCard>
        <GlowCard kicker="Risks" title="Risk register" summary={risks.length ? "Recorded risks from doctrine and the open epoch." : "No risks recorded."} testId="risks">
          <ConstraintList label="Risks" items={risks} />
        </GlowCard>
        <BlockingDialogCard dialog={state.dialogs} />
      </div>
      <div className="lower">
        <GlowCard kicker="Colonists" title="Roster" summary={state.colonists.length ? `${state.colonists.length} in the latest snapshot.` : "No colonist snapshot."} testId="colonists">
          {state.colonists.length === 0 ? <p className="dim">No colonist snapshot.</p> : state.colonists.slice(0, 4).map((pawn) => <ColonistCard key={pawn.pawn_id} pawn={pawn} />)}
        </GlowCard>
        <GlowCard kicker="Trends" title="Resources" summary="Metric samples write on the existing sampler cadence. Missing values stay not recorded, not zero." testId="trends">
          <div className="trend-grid">
            <MiniTrendChart label="Food" values={samples.map((item) => item.food_days)} summary={seriesSummary("Food days", samples.map((item) => item.food_days))} />
            <MiniTrendChart label="Medicine" values={samples.map((item) => item.medicine ?? null)} summary={seriesSummary("Medicine", samples.map((item) => item.medicine ?? null), 0)} tone="teal" />
            <MiniTrendChart label="Power" values={samples.map((item) => item.power_margin ?? null)} summary={seriesSummary("Power margin", samples.map((item) => item.power_margin ?? null), 0)} tone="orange" />
            <MiniTrendChart label="Population" values={samples.map((item) => item.population)} summary={seriesSummary("Population", samples.map((item) => item.population), 0)} tone="blue" />
            <MiniTrendChart label="Wealth" values={samples.map((item) => item.wealth ?? null)} summary={seriesSummary("Wealth", samples.map((item) => item.wealth ?? null), 0)} tone="violet" />
            <MiniTrendChart label="Research" values={samples.map((item) => item.research_progress ?? null)} summary={seriesSummary("Research progress", samples.map((item) => item.research_progress ?? null))} tone="magenta" />
          </div>
        </GlowCard>
        <SystemHealthCard state={state} />
      </div>
    </div>
  );
}

function alertSummary(state: DashState): string {
  if (state.alerts.length === 0) {
  if (state.data_health?.status === "DATA_ERROR" || state.data_health?.status === "DB_MISMATCH" || state.data_health?.status === "DASHBOARD_DB_MISMATCH") {
      return emptyAlertsMessage(state);
    }
    return "No incidents are stored for this run.";
  }
  const active = state.alerts.filter((item) => item.active).length;
  const resolved = state.alerts.length - active;
  return `${active} active, ${resolved} resolved in the recent ledger window.`;
}

function intelTone(status: string): "teal" | "amber" | "red" | "blue" | "violet" {
  const s = status.toUpperCase();
  if (s === "OK" || s === "AVAILABLE") return "teal";
  if (s === "DATA_ERROR" || s === "DEGRADED") return "red";
  if (s === "PARTIAL" || s === "NEEDS_PROBE" || s === "UNKNOWN") return "amber";
  if (s === "NOT_EXPOSED" || s === "DEFERRED") return "violet";
  return "blue";
}

function BucketList({ label, items }: { label: string; items: string[] }) {
  return (
    <div>
      <span className="micro">{label}</span>
      {items.length === 0 ? <p className="dim">none / UNKNOWN</p> : null}
      {items.length > 0 ? (
        <ul className="list">
          {items.map((item) => (
            <li key={`${label}-${item}`}>{item}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function IntelligenceOverviewPanel({ state }: { state: DashState }) {
  const intel = state.intelligence ?? emptyIntelligence;
  const summary = intel.present
    ? `Freshness ${intel.freshness_label} · tick ${intel.observation_tick ?? "UNKNOWN"} · status ${intel.status}`
    : intel.truth_note || "Intelligence store not loaded — UNKNOWN, not healthy zeros.";
  return (
    <GlowCard kicker="Colony intelligence" title="Intelligence overview" summary={summary} testId="intelligence-overview">
      <p className="dim">{intel.truth_note}</p>
      <p className="dim">{intel.combat_frozen_note}</p>
      <div className="intel-grid" data-testid="intelligence-domain-grid">
        {intel.overview.length === 0 ? <p className="dim">No domain cards — NO_DATA.</p> : null}
        {intel.overview.map((card) => (
          <article key={card.domain} className="intel-domain" data-testid={`intel-domain-${card.domain}`}>
            <header className="row">
              <strong>{card.title}</strong>
              <StatusPill tone={intelTone(card.status)}>{card.status}</StatusPill>
            </header>
            <p>{card.summary}</p>
            <p className="dim">
              Freshness {card.freshness_label}
              {card.observation_tick != null ? ` · tick ${card.observation_tick}` : " · tick UNKNOWN"}
            </p>
            {card.highlights.length > 0 ? (
              <ul className="list">
                {card.highlights.slice(0, 4).map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            ) : null}
            {card.evidence_gaps.length > 0 ? (
              <p className="dim">Gaps: {card.evidence_gaps.slice(0, 2).join(" · ")}</p>
            ) : null}
          </article>
        ))}
      </div>
      {intel.metrics.length > 0 ? (
        <div className="metric-row" data-testid="intelligence-metrics">
          {intel.metrics.map((metric) => (
            <div key={metric.key} className="strip-item">
              <span className="micro">{metric.label}</span>
              <strong>{metric.display}</strong>
              <span className="dim">
                {metric.band} · {metric.provenance}
              </span>
            </div>
          ))}
        </div>
      ) : null}
    </GlowCard>
  );
}

export function IntelligenceSwotPanel({ state }: { state: DashState }) {
  const swot = (state.intelligence ?? emptyIntelligence).swot;
  const sections: Array<{
    key: "strengths" | "weaknesses" | "opportunities" | "threats" | "hard_constraints" | "single_point_failures" | "bottlenecks";
    label: string;
  }> = [
    { key: "strengths", label: "Strengths" },
    { key: "weaknesses", label: "Weaknesses" },
    { key: "opportunities", label: "Opportunities" },
    { key: "threats", label: "Threats" },
    { key: "hard_constraints", label: "Hard constraints" },
    { key: "single_point_failures", label: "Single-point failures" },
    { key: "bottlenecks", label: "Bottlenecks" },
  ];
  return (
    <GlowCard
      kicker="SWOT / SPF"
      title={swot.present ? "Evidence-backed synthesis" : "Synthesis UNKNOWN"}
      summary={swot.note || "Strategic items require persisted synthesis — never invented."}
      testId="intelligence-swot"
    >
      {!swot.present ? <p className="dim">Strategic synthesis not available.</p> : null}
      {sections.map(({ key, label }) => {
        const items = swot[key];
        if (!Array.isArray(items)) return null;
        return (
          <div key={key}>
            <span className="micro">{label}</span>
            {items.length === 0 ? <p className="dim">none recorded</p> : null}
            {items.slice(0, 5).map((item) => (
              <div key={item.item_id} className="feed-row">
                <div className="row">
                  <strong>{item.title}</strong>
                  <SeverityBadge severity={item.severity} />
                </div>
                <p className="dim">
                  {item.kind} · {item.provenance}
                  {item.evidence[0] ? ` · ${item.evidence[0]}` : ""}
                </p>
              </div>
            ))}
          </div>
        );
      })}
    </GlowCard>
  );
}

export function IntelligenceCapabilityPanel({ state }: { state: DashState }) {
  const intel = state.intelligence ?? emptyIntelligence;
  return (
    <GlowCard
      kicker="Capabilities"
      title="Role coverage matrix"
      summary="Coverage bands stay UNKNOWN when not derived — capable_count is never faked as 0."
      testId="intelligence-capability"
    >
      {intel.capability_roles.length === 0 ? <p className="dim">Capability matrix NO_DATA.</p> : null}
      {intel.capability_roles.map((role) => (
        <div key={role.role} className="feed-row">
          <div className="row">
            <strong>{role.role}</strong>
            <StatusPill tone={intelTone(role.coverage)}>{role.coverage}</StatusPill>
          </div>
          <p className="dim">
            Primary {role.primary_name || "UNKNOWN"} · capable{" "}
            {role.capable_count === null || role.capable_count === undefined ? "UNKNOWN" : role.capable_count}
          </p>
        </div>
      ))}
      <span className="micro">Recruitment needs</span>
      {intel.recruitment_needs.length === 0 ? <p className="dim">No recruitment gaps recorded.</p> : null}
      {intel.recruitment_needs.map((need) => (
        <p key={`${need.role}-${need.priority}`}>
          {need.priority} {need.role} · coverage {need.coverage}
        </p>
      ))}
    </GlowCard>
  );
}

export function IntelligenceColonistPanel({ state }: { state: DashState }) {
  const cards = (state.intelligence ?? emptyIntelligence).colonist_cards;
  return (
    <GlowCard
      kicker="Human capital"
      title="Colonist strategic cards"
      summary="Development plans only — no skill editing."
      testId="intelligence-colonists"
    >
      {cards.length === 0 ? <p className="dim">No pawn development plans persisted.</p> : null}
      <div className="colonist-grid">
        {cards.map((card) => (
          <article key={card.pawn_id} className="colonist-card">
            <strong>{card.name || `Pawn ${card.pawn_id}`}</strong>
            <p>Primary {card.primary_role || "UNKNOWN"}</p>
            <p className="dim">Secondary {card.secondary_role || "—"}</p>
            <p className="dim">Equipment risk {card.equipment_risk_posture || "UNKNOWN"}</p>
            {card.development_targets[0] ? <p className="dim">Target {card.development_targets[0]}</p> : null}
          </article>
        ))}
      </div>
    </GlowCard>
  );
}

export function IntelligenceMapWorldPanel({ state }: { state: DashState }) {
  const intel = state.intelligence ?? emptyIntelligence;
  return (
    <>
      <GlowCard
        kicker="Map intelligence"
        title="Base site candidates"
        summary="Candidate IDs + scores only. Cell grids omitted."
        testId="intelligence-map"
      >
        {intel.map_candidates.length === 0 ? <p className="dim">No map candidates (UNKNOWN / NO_DATA).</p> : null}
        {intel.map_candidates.map((cand) => (
          <div key={cand.candidate_id} className="feed-row">
            <strong>{cand.candidate_id}</strong>
            <p className="dim">
              Build {cand.buildable_score ?? "UNKNOWN"} · Fertility {cand.fertility_score ?? "UNKNOWN"} · Defense{" "}
              {cand.defense_score ?? "UNKNOWN"}
            </p>
            {cand.reasons[0] ? <p>{cand.reasons[0]}</p> : null}
          </div>
        ))}
      </GlowCard>
      <GlowCard kicker="World" title="Factions & quests" summary="Goodwill stays null when NEEDS_PROBE. Auto-accept forbidden." testId="intelligence-world">
        {intel.factions.length === 0 ? <p className="dim">Factions UNKNOWN / NEEDS_PROBE.</p> : null}
        {intel.factions.map((fac) => (
          <p key={fac.faction_id || fac.name || "fac"}>
            {fac.name || fac.faction_id || "faction"} · {fac.posture} · goodwill{" "}
            {fac.goodwill === null || fac.goodwill === undefined ? "UNKNOWN" : fac.goodwill}
          </p>
        ))}
        <span className="micro">Quests</span>
        {intel.quests.length === 0 ? <p className="dim">No quest opportunities recorded.</p> : null}
        {intel.quests.map((quest) => (
          <p key={quest.quest_id || quest.label}>
            {quest.label} · {quest.band} · accept forbidden={String(quest.auto_accept_forbidden)}
          </p>
        ))}
      </GlowCard>
    </>
  );
}

export function IntelligenceConstructionCalendarPanel({ state }: { state: DashState }) {
  const intel = state.intelligence ?? emptyIntelligence;
  const c = intel.construction;
  return (
    <>
      <GlowCard
        kicker="Construction"
        title={`Phase ${c.phase}`}
        summary={c.note || "MUST / NEXT / LATER / DEFERRED — project IDs only."}
        testId="intelligence-construction"
      >
        <BucketList label="MUST" items={c.must} />
        <BucketList label="NEXT" items={c.next} />
        <BucketList label="LATER" items={c.later} />
        <BucketList label="DEFERRED" items={c.deferred} />
        {c.material_note ? <p className="dim">{c.material_note}</p> : null}
        {c.labor_note ? <p className="dim">{c.labor_note}</p> : null}
      </GlowCard>
      <GlowCard
        kicker="Calendar"
        title="Strategic deadlines"
        summary="No storyteller raid prediction. Ritual calendar may be NOT_EXPOSED."
        testId="intelligence-calendar"
      >
        {intel.calendar_deadlines.length === 0 ? <p className="dim">No deadlines persisted.</p> : null}
        {intel.calendar_deadlines.map((item) => (
          <div key={item.deadline_id} className="feed-row">
            <div className="row">
              <strong>{item.label}</strong>
              <StatusPill tone={intelTone(item.status)}>{item.status}</StatusPill>
            </div>
            <p className="dim">
              {item.kind} · {item.horizon} · days{" "}
              {item.days_estimate === null || item.days_estimate === undefined ? "UNKNOWN" : item.days_estimate}
            </p>
          </div>
        ))}
      </GlowCard>
      <GlowCard kicker="Evidence gaps" title="Honest unknowns" summary="NOT_EXPOSED / NEEDS_PROBE / UNKNOWN stay labeled." testId="intelligence-gaps">
        {intel.evidence_gaps.length === 0 ? <p className="dim">No gap list yet.</p> : null}
        {intel.evidence_gaps.slice(0, 12).map((gap) => (
          <p key={gap.gap_id} className="dim">
            [{gap.domain}/{gap.status}] {gap.label}
          </p>
        ))}
      </GlowCard>
    </>
  );
}

