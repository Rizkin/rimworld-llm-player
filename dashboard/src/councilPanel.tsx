import { useEffect, useMemo, useState } from "react";
import { guardianIconSrc, guardianPressureFromSeverity } from "./colonyStress";
import { GlowCard, SeverityBadge, StatusPill } from "./components";
import {
  HISTORICAL_LABEL,
  NOT_AVAILABLE,
  buildWhyDirective,
  councilFetchPath,
  emptyCouncilView,
  installTone,
  normalizeCouncilView,
  orderStatusCaption,
  orderStatusTone,
  type CouncilView,
  type GuardianCardRow,
} from "./council";
import type { DashState } from "./types";

function GuardianCard({ guardian }: { guardian: GuardianCardRow }) {
  const [open, setOpen] = useState(false);
  const assessment =
    guardian.assessment ||
    (guardian.risks?.length ? guardian.risks.join("; ") : null) ||
    NOT_AVAILABLE;
  const evidence = guardian.evidence?.length ? guardian.evidence : null;
  const suggestions = guardian.suggestions?.length
    ? guardian.suggestions
    : guardian.objectives?.length
      ? guardian.objectives
      : null;
  const constraints = guardian.constraints?.length ? guardian.constraints : null;
  const icon = guardianIconSrc(guardian.guardian_id);
  const pressure = guardianPressureFromSeverity(guardian.severity);
  const sevClass = guardian.severity ? `sev-${String(guardian.severity).toUpperCase()}` : "";

  return (
    <article
      className={`guardian-card ${sevClass}`}
      data-testid={`guardian-card-${guardian.guardian_id}`}
      data-guardian-id={guardian.guardian_id}
    >
      <header className="row">
        <div className="guardian-identity">
          <img src={icon} alt="" className="guardian-icon" width={28} height={28} data-testid={`guardian-icon-${guardian.guardian_id}`} />
          <div>
            <span className="micro">
              Rank {guardian.rank} · static
            </span>
            <strong>{guardian.label}</strong>
            <p className="dim">{guardian.guardian_id}</p>
          </div>
        </div>
        <div className="guardian-meta">
          {guardian.severity ? <SeverityBadge severity={guardian.severity} /> : <span className="dim">{NOT_AVAILABLE}</span>}
          <button type="button" className="ghost-btn" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
            {open ? "Collapse" : "Expand"}
          </button>
        </div>
      </header>
      <div className="guardian-pressure-inline" aria-hidden="true">
        <span style={{ width: `${pressure ?? 0}%` }} />
      </div>
      <p className="dim">
        Top risk {guardian.top_risk ?? NOT_AVAILABLE} · candidate {guardian.top_candidate ?? NOT_AVAILABLE}
      </p>
      {open ? (
        <div className="guardian-expand" data-testid={`guardian-expand-${guardian.guardian_id}`}>
          <p>
            <span className="micro">Assessment</span>
            {assessment}
          </p>
          <p>
            <span className="micro">Evidence</span>
            {evidence ? evidence.join("; ") : NOT_AVAILABLE}
          </p>
          <p>
            <span className="micro">Suggestions</span>
            {suggestions ? suggestions.join("; ") : NOT_AVAILABLE}
          </p>
          <p>
            <span className="micro">Constraints</span>
            {constraints ? constraints.join("; ") : NOT_AVAILABLE}
          </p>
        </div>
      ) : null}
    </article>
  );
}

function OrderList({ title, items, testId }: { title: string; items: string[]; testId: string }) {
  return (
    <div data-testid={testId}>
      <span className="micro">{title}</span>
      {items.length === 0 ? <p className="dim">{NOT_AVAILABLE}</p> : null}
      {items.length > 0 ? (
        <ol className="order-list">
          {items.map((id, index) => (
            <li key={`${testId}-${id}-${index}`}>
              {index + 1}. {id}
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}

export function GuardianCouncilPanel({
  state,
  embedded,
}: {
  state: DashState;
  /** Optional preloaded council block (tests / fixtures). */
  embedded?: Partial<CouncilView> | Record<string, unknown> | null;
}) {
  const runId = state.run.run_id;
  const [view, setView] = useState<CouncilView>(() =>
    normalizeCouncilView(embedded ?? (state.council as Record<string, unknown> | undefined)),
  );
  const [cycleId, setCycleId] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (embedded) {
      setView(normalizeCouncilView(embedded));
      return;
    }
    let stop = false;
    const load = async () => {
      try {
        const path = councilFetchPath(runId, cycleId);
        const response = await fetch(path);
        if (!response.ok) throw new Error(`council ${response.status}`);
        const body = (await response.json()) as Record<string, unknown>;
        if (!stop) {
          setView(normalizeCouncilView(body));
          setLoadError(null);
        }
      } catch {
        // Fall back to embedded live projection on DashState.
        if (!stop) {
          setView(normalizeCouncilView(state.council as Record<string, unknown> | undefined));
          setLoadError("Council endpoint unreachable; showing embedded snapshot fields.");
        }
      }
    };
    void load();
    return () => {
      stop = true;
    };
  }, [runId, cycleId, embedded, state.council]);

  const why = useMemo(() => buildWhyDirective(view), [view]);
  const present = view.present || Boolean(state.council?.present);
  if (!present && !embedded) {
    return (
      <GlowCard
        kicker="Strategy system"
        title="Guardian Council"
        summary="Council is not active on this run."
        testId="guardian-council"
      >
        <p className="dim">NO CURRENT COUNCIL CYCLE</p>
      </GlowCard>
    );
  }

  const display = present ? view : emptyCouncilView();
  const installToneClass = installTone(display.install_source, display.is_qwen_success);
  const orderTone = orderStatusTone(display.model_order_status);
  const historical = display.historical || (cycleId != null && display.cycles.some((c) => c.cycle_id === cycleId && c.is_current === false));

  return (
    <div className="council-stack" data-testid="guardian-council-root">
      <GlowCard
        kicker="Strategy system"
        title="Guardian Council"
        summary={`${display.model ?? "qwen/qwen3.7-flash"} · ${display.status_label ?? "ACTIVE"}`}
        testId="guardian-council"
        emphasis
      >
        <div className="row council-toolbar">
          <label className="field council-select">
            Run / cycle
            <select
              aria-label="Council cycle"
              data-testid="council-cycle-select"
              value={cycleId ?? ""}
              onChange={(event) => setCycleId(event.target.value || null)}
            >
              <option value="">Current cycle</option>
              {display.cycles.map((cycle) => (
                <option key={cycle.cycle_id} value={cycle.cycle_id}>
                  {cycle.label || cycle.cycle_id}
                  {cycle.is_current ? " (current)" : ` · ${HISTORICAL_LABEL}`}
                </option>
              ))}
            </select>
          </label>
          {historical ? (
            <StatusPill tone="amber" title="Viewing a past cycle">
              {HISTORICAL_LABEL}
            </StatusPill>
          ) : (
            <StatusPill tone="teal">CURRENT</StatusPill>
          )}
        </div>
        {loadError ? <p className="dim">{loadError}</p> : null}

        <div className="install-row" data-testid="council-install">
          <StatusPill tone={installToneClass}>
            Install {display.install_source ?? NOT_AVAILABLE}
          </StatusPill>
          {display.is_qwen_success ? (
            <span className="dim">Qwen provider success</span>
          ) : (
            <span className="dim" data-testid="council-not-qwen">
              Not a Qwen success
              {display.install_source === "BASELINE_SURVIVAL" ? " · baseline fallback" : ""}
              {display.failure_class ? ` · ${display.failure_class}` : ""}
            </span>
          )}
          <p className="dim">{display.install_label ?? NOT_AVAILABLE}</p>
        </div>

        <p data-testid="council-directive-id">Directive {display.directive_id ?? NOT_AVAILABLE}</p>
        <p>
          Snapshot {display.snapshot_id ?? NOT_AVAILABLE}
          {display.cycle_id ? ` · cycle ${display.cycle_id}` : ""}
        </p>
        <p className="dim">
          Schema {display.council_schema_version ?? NOT_AVAILABLE} · Arbiter policy{" "}
          {display.arbiter_policy_version ?? NOT_AVAILABLE} · Compiler{" "}
          {display.compiler_policy_version ?? NOT_AVAILABLE}
        </p>
        {display.amendment_id ? <p className="dim">Emergency amendment {display.amendment_id}</p> : null}
        {display.strategic_intent ? <p>{display.strategic_intent}</p> : null}
        <div className="authority-stack" data-testid="council-authority">
          <span className="micro">Authority stack</span>
          <ol className="order-list">
            <li>Guardian Council</li>
            <li>Five-Day Directive</li>
            <li>Needle</li>
            <li>ActionExecutor</li>
          </ol>
          <p className="dim">Reflex is an immediate safety override — not a queued chain step.</p>
          {historical || display.legacy_label?.includes("LEGACY") ? (
            <p className="dim" data-testid="council-legacy">
              {display.legacy_label}: Grand {display.grand_state} · Commander {display.commander_state}
            </p>
          ) : null}
        </div>
      </GlowCard>

      <GlowCard
        kicker="Guardians"
        title={`${display.guardian_count || display.guardians.length} domain cards`}
        summary="Static rank is display order. Severity is independent and does not rewrite rank."
        testId="council-guardians"
      >
        <div className="guardian-grid" data-testid="council-guardian-grid">
          {display.guardians.length === 0 ? <p className="dim">{NOT_AVAILABLE}</p> : null}
          {display.guardians.map((g) => (
            <GuardianCard key={g.guardian_id} guardian={g} />
          ))}
        </div>
      </GlowCard>

      <div className="council-why-rail" data-testid="council-why-rail">
        <GlowCard
          kicker="Why"
          title="Why this directive"
          summary="Persisted fields only. No explanation model."
          testId="council-why-card"
        >
          <div className="why-block" data-testid="council-why">
            <dl className="why-grid">
              {why.map((row) => (
                <div key={row.key} data-testid={`why-${row.key}`}>
                  <dt>{row.label}</dt>
                  <dd>{row.value}</dd>
                </div>
              ))}
            </dl>
          </div>
        </GlowCard>

        <GlowCard
          kicker="Arbiter"
          title="Conflicts & locks"
          summary="Material conflicts and locked allocations from the persisted Arbiter decision."
          testId="council-arbiter"
        >
          {display.arbiter_conflicts.length === 0 ? <p className="dim">{NOT_AVAILABLE}</p> : null}
          {display.arbiter_conflicts.map((item, index) => (
            <p key={`arb-${index}`} className="feed-row">
              {typeof item.kind === "string" ? `${item.kind}: ` : ""}
              {typeof item.summary === "string"
                ? item.summary
                : typeof item.key === "string"
                  ? `${item.key}${item.winner != null ? ` → ${String(item.winner)}` : ""}`
                  : JSON.stringify(item)}
            </p>
          ))}
          <p className="dim" data-testid="council-needle">
            Needle {display.needle_source ?? NOT_AVAILABLE}
            {display.needle_source_id ? ` · ${display.needle_source_id}` : ""}
          </p>
        </GlowCard>

        <GlowCard
          kicker="Compiler order"
          title="Requested vs compiled"
          summary={orderStatusCaption(display.model_order_status)}
          testId="council-order"
        >
          <div className="row">
            <StatusPill tone={orderTone} title={orderStatusCaption(display.model_order_status)}>
              {display.model_order_status ?? NOT_AVAILABLE}
            </StatusPill>
            {display.model_order_status === "MODEL_ORDER_CANONICALIZED" ? (
              <span className="dim" data-testid="order-canonicalized-success">
                Success — not a fallback
              </span>
            ) : null}
          </div>
          <div className="order-compare">
            <OrderList title="Qwen requested order" items={display.model_requested_order} testId="order-requested" />
            <OrderList title="Compiled order" items={display.effective_compiled_order} testId="order-compiled" />
          </div>
          <div data-testid="order-corrections">
            <span className="micro">Corrections</span>
            {display.corrections.length === 0 ? <p className="dim">{NOT_AVAILABLE}</p> : null}
            {display.corrections.map((c) => (
              <p key={`${c.objective_id}-${c.model_requested_index}`} className="dim">
                {c.objective_id}: requested #{c.model_requested_index} → compiled #{c.effective_compiled_index} · {c.reason}
              </p>
            ))}
          </div>
        </GlowCard>
      </div>
    </div>
  );
}
