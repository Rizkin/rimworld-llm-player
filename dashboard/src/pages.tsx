import { useEffect, useMemo, useState } from "react";
import {
  AlertStack,
  AiChainCard,
  BlockingDialogCard,
  ColonistCard,
  ConcernList,
  GlowCard,
  HomeDeck,
  IntelligenceCapabilityPanel,
  IntelligenceColonistPanel,
  IntelligenceConstructionCalendarPanel,
  IntelligenceMapWorldPanel,
  IntelligenceOverviewPanel,
  IntelligenceSwotPanel,
  LayerStatusCard,
  StrategySummaryCard,
  SystemHealthCard,
  TimelineFeed,
} from "./components";
import { concernSummary, controlSummary, emptyActionsMessage, layersFrom } from "./model";
import type { DashState, RunItem } from "./types";

interface StrategyProfile {
  name: string;
  preset: string;
  vector?: Record<string, number>;
  emergency_reviews?: boolean;
  plan_royalty?: boolean;
  plan_ideology?: boolean;
  plan_biotech?: boolean;
  plan_anomaly?: boolean;
}

interface StrategyPanel {
  active?: StrategyProfile;
  desired?: StrategyProfile | null;
  policy_change_pending?: boolean;
  cadence?: {
    grand_strategy_days: number;
    strategic_epoch_days: number;
    needle_interval_hours: number;
  };
  cadence_ticks?: { grand: number; strategist: number; needle: number };
}

const SLIDER_KEYS = [
  "survival_priority",
  "expansion_appetite",
  "combat_aggression",
  "research_ambition",
  "construction_ambition",
  "trade_appetite",
  "defense_investment",
] as const;

function ticksLabel(ticks: number | undefined, unit: "d" | "h"): string {
  if (ticks == null) return "—";
  if (unit === "d") return `${(ticks / 60_000).toFixed(2)}d / ${ticks} ticks`;
  return `${(ticks / 2_500).toFixed(2)}h / ${ticks} ticks`;
}

export function StrategyPage({ state }: { state: DashState }) {
  const runId = state.run.run_id;
  const [profiles, setProfiles] = useState<StrategyProfile[]>([]);
  const [panel, setPanel] = useState<StrategyPanel>({});
  const [preset, setPreset] = useState("Moderate");
  const [sliders, setSliders] = useState<Record<string, number>>({});
  const [grandDays, setGrandDays] = useState(10);
  const [epochDays, setEpochDays] = useState(2);
  const [needleHours, setNeedleHours] = useState(6);
  const [notice, setNotice] = useState<string | null>(null);

  const cadence = state.controller as DashState["controller"] & {
    ai_cadence?: {
      next_needle_tick?: number | null;
      next_strategist_tick?: number | null;
      next_grand_tick?: number | null;
    };
  };
  const tick = state.game.game_tick ?? 0;
  const schedule = useMemo(() => {
    const raw = (state as DashState & { ai_cadence?: Record<string, number | null> }).ai_cadence
      ?? (cadence as { ai_cadence?: Record<string, number | null> }).ai_cadence
      ?? {};
    const nextNeedle = typeof raw.needle_next_due_tick === "number" ? raw.needle_next_due_tick : null;
    const nextStrategist = typeof raw.strategist_next_due_tick === "number" ? raw.strategist_next_due_tick : null;
    const nextGrand = typeof raw.grand_next_due_tick === "number" ? raw.grand_next_due_tick : null;
    const reviewing = Boolean(state.controller.grand_strategy_phase === "REVIEWING" || state.controller.epoch_phase === "COMMANDER_REVIEW");
    const suspended = state.run.badge.startsWith("GAME_PAUSED_") || state.game.paused === true;
    return {
      nextNeedle,
      nextStrategist,
      nextGrand,
      state: reviewing ? "REVIEWING" : suspended ? "SUSPENDED" : "WAITING",
    };
  }, [cadence, state]);

  async function refreshPanel() {
    const query = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
    const response = await fetch(`/api/dashboard/strategy${query}`);
    if (!response.ok) return;
    const body = (await response.json()) as StrategyPanel & { profile?: StrategyProfile };
    setPanel(body);
    const active = body.active ?? body.profile;
    if (active?.preset) setPreset(active.preset);
    if (active?.vector) setSliders({ ...active.vector });
    if (body.cadence) {
      setGrandDays(body.cadence.grand_strategy_days);
      setEpochDays(body.cadence.strategic_epoch_days);
      setNeedleHours(body.cadence.needle_interval_hours);
    }
  }

  useEffect(() => {
    void fetch("/api/dashboard/strategy/profiles")
      .then((response) => response.json())
      .then((body: StrategyProfile[]) => setProfiles(body))
      .catch(() => setProfiles([]));
    void refreshPanel();
  }, [runId]);

  async function applyPersonality() {
    if (!runId) {
      setNotice("Start a run before changing personality");
      return;
    }
    const base = profiles.find((item) => item.preset === preset);
    if (!base) return;
    const vector = { ...(base.vector ?? {}), ...sliders };
    const response = await fetch("/api/dashboard/config/personality", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        run_id: runId,
        preset,
        vector,
        emergency_reviews: base.emergency_reviews ?? true,
        plan_royalty: base.plan_royalty ?? true,
        plan_ideology: base.plan_ideology ?? true,
        plan_biotech: base.plan_biotech ?? true,
        plan_anomaly: base.plan_anomaly ?? true,
      }),
    });
    if (!response.ok) {
      setNotice("Personality request rejected");
      return;
    }
    setNotice("Personality change PENDING — GameLoop will pause for Grand+Strategist review");
    await refreshPanel();
  }

  async function applyCadence() {
    if (!runId) {
      setNotice("Start a run before changing cadence");
      return;
    }
    const response = await fetch("/api/dashboard/config/cadence", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        run_id: runId,
        grand_strategy_days: grandDays,
        strategic_epoch_days: epochDays,
        needle_interval_hours: needleHours,
      }),
    });
    if (!response.ok) {
      setNotice("Cadence request rejected (check Grand > Strategist > Needle ordering)");
      return;
    }
    setNotice("Cadence change PENDING — next boundaries use T + new interval");
    await refreshPanel();
  }

  const activeName = panel.active?.preset ?? preset;
  const desiredName = panel.desired?.preset;
  const pending = panel.policy_change_pending ? "POLICY CHANGE PENDING" : "IN SYNC";

  return (
    <div className="page-stack">
      <AiChainCard state={state} />
      <StrategySummaryCard state={state} />
      <IntelligenceOverviewPanel state={state} />
      <IntelligenceSwotPanel state={state} />
      <IntelligenceCapabilityPanel state={state} />
      <IntelligenceColonistPanel state={state} />
      <IntelligenceMapWorldPanel state={state} />
      <IntelligenceConstructionCalendarPanel state={state} />
      <GlowCard
        kicker="AI PERSONALITY"
        title={activeName || "Unselected"}
        summary="Controller personality only. Never drafts, builds, pauses, or calls RIMAPI."
        testId="personality"
      >
        <p className="dim">
          ACTIVE {activeName || "—"} · DESIRED {desiredName || "—"} · {pending}
        </p>
        <label className="field">
          Preset
          <select value={preset} onChange={(event) => setPreset(event.target.value)} aria-label="Personality preset">
            {profiles.map((item) => (
              <option key={item.preset} value={item.preset}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <div className="slider-grid">
          {SLIDER_KEYS.map((key) => (
            <label key={key} className="field">
              {key.replaceAll("_", " ")}
              <input
                type="range"
                min={0}
                max={100}
                value={sliders[key] ?? 50}
                onChange={(event) => setSliders((prev) => ({ ...prev, [key]: Number(event.target.value) }))}
                aria-label={key}
              />
              <span>{sliders[key] ?? 50}</span>
            </label>
          ))}
        </div>
        <button type="button" className="primary-btn" onClick={() => void applyPersonality()}>
          APPLY
        </button>
      </GlowCard>
      <GlowCard
        kicker="AI CADENCE"
        title={`${grandDays}d / ${epochDays}d / ${needleHours}h`}
        summary="Grand days, Strategist days, Needle hours. Bounds Grand 2–60d, Strategist 0.5–10d, Needle 1–24h."
        testId="cadence"
      >
        <label className="field">
          Grand strategy days
          <input type="number" min={2} max={60} step={1} value={grandDays} onChange={(event) => setGrandDays(Number(event.target.value))} />
          <span>{ticksLabel(grandDays * 60_000, "d")}</span>
        </label>
        <label className="field">
          Strategist epoch days
          <input type="number" min={0.5} max={10} step={0.5} value={epochDays} onChange={(event) => setEpochDays(Number(event.target.value))} />
          <span>{ticksLabel(epochDays * 60_000, "d")}</span>
        </label>
        <label className="field">
          Needle interval hours
          <input type="number" min={1} max={24} step={1} value={needleHours} onChange={(event) => setNeedleHours(Number(event.target.value))} />
          <span>{ticksLabel(needleHours * 2_500, "h")}</span>
        </label>
        {panel.cadence_ticks ? (
          <p className="dim">
            Active ticks · Grand {panel.cadence_ticks.grand} · Strategist {panel.cadence_ticks.strategist} · Needle {panel.cadence_ticks.needle}
          </p>
        ) : null}
        <button type="button" className="primary-btn" onClick={() => void applyCadence()}>
          APPLY CADENCE
        </button>
        <div className="schedule-rail" data-testid="schedule-rail">
          <p>
            Schedule state <strong>{schedule.state}</strong> · tick {tick}
          </p>
          <p>Needle in {schedule.nextNeedle == null ? "—" : Math.max(0, schedule.nextNeedle - tick)} ticks</p>
          <p>Strategist in {schedule.nextStrategist == null ? "—" : Math.max(0, schedule.nextStrategist - tick)} ticks</p>
          <p>Grand in {schedule.nextGrand == null ? "—" : Math.max(0, schedule.nextGrand - tick)} ticks</p>
        </div>
      </GlowCard>
      {notice ? <p className="notice">{notice}</p> : null}
      <GlowCard kicker="AI control" title="Layers" summary={controlSummary(state)} testId="strategy-layers">
        {layersFrom(state).map((layer) => (
          <LayerStatusCard key={layer.id} layer={layer} />
        ))}
      </GlowCard>
      <GlowCard kicker="Proposals" title="Recorded plan" summary="Short operational notes from the latest planner row. Not a reasoning trace." testId="proposals">
        <p>Route {state.planner.planner_route}</p>
        <p>Trigger {state.planner.trigger ?? "—"}</p>
        <p>Accepted {state.planner.accepted_summary ?? "none recorded"}</p>
        <p>Rejected {state.planner.rejected_summary ?? "none recorded"}</p>
        <p className="dim">{state.knowledge.note || "Strategy cards are not loaded yet."}</p>
        {state.knowledge.cards.map((card) => (
          <div key={card.card_id}>{card.title}</div>
        ))}
      </GlowCard>
    </div>
  );
}

export function ColonistsPage({ people }: { people: DashState["colonists"] }) {
  return (
    <div className="page-stack">
      <GlowCard kicker="Roster" title="Colonists" summary={people.length ? `${people.length} colonists in the snapshot.` : "No colonist snapshot."} testId="colonists-page">
        {people.length === 0 ? <p className="dim">No colonist snapshot.</p> : <div className="colonist-grid">{people.map((pawn) => <ColonistCard key={pawn.pawn_id} pawn={pawn} />)}</div>}
      </GlowCard>
    </div>
  );
}

export function TimelinePage({ state }: { state: DashState }) {
  return (
    <div className="page-stack">
      <GlowCard kicker="Feed" title="Timeline" summary="AI decisions, semantic actions, alerts, dialogs when instrumented, lifecycle, and saves." testId="timeline-page">
        <TimelineFeed rows={state.timeline} />
      </GlowCard>
      <GlowCard kicker="Actions" title="Semantic results" summary="Latest action results from the ledger." testId="actions">
        {state.actions.length === 0 ? <p className="dim">{emptyActionsMessage(state)}</p> : null}
        {state.actions.map((item) => (
          <div key={item.intent_id} className="feed-row">
            <div className="row">
              <span>tick {item.game_tick ?? "—"} · {item.source ?? "controller"}</span>
              <span>{item.result}</span>
            </div>
            <strong>{item.kind}</strong>
            <p className="dim">{item.target || item.semantic || item.category || "no target"}</p>
          </div>
        ))}
      </GlowCard>
    </div>
  );
}

export function SystemPage({ state }: { state: DashState }) {
  const cadence = (state as DashState & { metrics?: { cloud_cost_usd?: number } }).metrics;
  return (
    <div className="page-stack">
      <SystemHealthCard state={state} />
      <GlowCard kicker="AI metrics" title="Cadence calls" summary="Grand / Strategist / Needle scheduled and event counts when the controller publishes them." testId="ai-metrics">
        <p className="dim">Cloud cost {cadence?.cloud_cost_usd ?? "not available on /system yet"}</p>
        <p className="dim">Needle stays async and never owns pause.</p>
      </GlowCard>
      <GlowCard kicker="Concerns" title="Open concerns" summary={concernSummary(state.concerns)} testId="system-concerns">
        <ConcernList concerns={state.concerns} />
      </GlowCard>
      <GlowCard kicker="Incidents" title="Alerts" summary="Same ledger alerts as the command center." testId="system-alerts">
        <AlertStack alerts={state.alerts} state={state} />
      </GlowCard>
    </div>
  );
}

export function DialogsPage({ state }: { state: DashState }) {
  return (
    <div className="page-stack">
      <BlockingDialogCard dialog={state.dialogs} />
      <GlowCard kicker="Timeline" title="Dialog events" summary="Dialog rows appear here when the manager writes them. None are stored yet." testId="dialog-events">
        <TimelineFeed rows={state.timeline.filter((item) => item.category === "dialog")} empty="No dialog events are stored." />
      </GlowCard>
    </div>
  );
}

export function RunsPage({ items, onOpen }: { items: RunItem[]; onOpen: (id: string) => void }) {
  return (
    <div className="page-stack">
      <GlowCard kicker="Ledger" title="Runs" summary={items.length ? "Open a run to read its snapshot." : "No runs in the ledger."} testId="runs">
        {items.length === 0 ? <p className="dim">No runs in the ledger.</p> : null}
        {items.map((item) => (
          <div key={item.run_id} className="run-row row">
            <button type="button" onClick={() => onOpen(item.run_id)}>
              {item.run_id.slice(0, 8)}
            </button>
            <span>
              {item.ai_mode ?? "ai —"} · day {item.game_day ?? "—"} · pop {item.population ?? "—"}
              {item.outcome ? ` · ${item.outcome}` : ""}
            </span>
            <span className={`badge tone-${["LIVE", "RUNNING"].includes(item.badge) ? "teal" : "amber"}`}>{item.badge}</span>
          </div>
        ))}
      </GlowCard>
    </div>
  );
}

export function CommandCenter({ state }: { state: DashState }) {
  return <HomeDeck state={state} />;
}
