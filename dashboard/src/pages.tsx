import { useEffect, useMemo, useRef } from "react";
import { GlowCard, OverviewBrief } from "./components";
import { ColonyPageFromState, ColonyRoster } from "./colonistPresenter";
import {
  deriveColonyStress,
  guardianIconSrc,
  guardianPressureFromSeverity,
} from "./colonyStress";
import { GuardianPressureBars, StressGauge, SubsystemStrip } from "./colonyStressUi";
import { GuardianCouncilPanel } from "./councilPanel";
import { normalizeCouncilView } from "./council";
import { GUARDIAN_FIXTURE_IDS } from "./councilFixturesMeta";
import { runUsesLegacyHierarchy } from "./model";
import { PhosphorFeed } from "./phosphorFeed";
import type { DashState, RunItem } from "./types";

export { ColonyPageFromState };

/** @deprecated Prefer ColonyPageFromState — kept for legacy test imports. */
export function ColonistsPage({ people }: { people: DashState["colonists"] }) {
  return <ColonyRoster people={people} foodDays={null} population={people.length || null} />;
}

/** Phosphor Runs history window — separate from the live event stream. */
export function PhosphorRuns({
  items,
  onOpen,
  focus = false,
}: {
  items: RunItem[];
  onOpen: (id: string) => void;
  focus?: boolean;
}) {
  const ref = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (focus && ref.current) {
      ref.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
      ref.current.focus({ preventScroll: true });
    }
  }, [focus]);

  return (
    <section
      ref={ref}
      className={`phosphor-terminal phosphor-runs${focus ? " phosphor-focus" : ""}`}
      data-testid="phosphor-runs"
      aria-label="Runs history"
      tabIndex={-1}
    >
      <header className="phosphor-head">
        <div>
          <span className="micro">Terminal</span>
          <strong>RUNS</strong>
        </div>
        <p className="dim">Historical ledger · separate from live feed</p>
      </header>
      <div className="phosphor-scroll" data-testid="phosphor-runs-scroll">
        {items.length === 0 ? (
          <p className="phosphor-empty">No runs in the ledger.</p>
        ) : (
          <table className="runs-table phosphor-runs-table" data-testid="runs-table">
            <thead>
              <tr>
                <th scope="col">Run</th>
                <th scope="col">Day</th>
                <th scope="col">Pop</th>
                <th scope="col">Mode</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.run_id} className="run-row">
                  <td>
                    <button type="button" onClick={() => onOpen(item.run_id)}>
                      {item.run_id.slice(0, 8)}
                    </button>
                  </td>
                  <td>{item.game_day ?? "—"}</td>
                  <td>{item.population ?? "—"}</td>
                  <td>{item.ai_mode ?? "—"}</td>
                  <td>
                    <span className="phosphor-sev">{item.badge}</span>
                    {item.outcome ? <span className="phosphor-sum"> · {item.outcome}</span> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

/** Feed tab: two separate phosphor windows — live stream + runs history. */
export function FeedPage({
  state,
  runs = [],
  onOpenRun,
  focusRuns = false,
}: {
  state: DashState;
  runs?: RunItem[];
  onOpenRun?: (id: string) => void;
  focusRuns?: boolean;
}) {
  return (
    <div className="page-stack feed-page feed-dual" data-testid="feed-page">
      <div className="feed-dual-grid" data-testid="feed-dual-grid">
        <PhosphorFeed state={state} />
        <PhosphorRuns items={runs} onOpen={onOpenRun ?? (() => undefined)} focus={focusRuns} />
      </div>
    </div>
  );
}

/** @deprecated Standalone Runs page removed from nav — kept for Track E unit tests. */
export function RunsPage({ items, onOpen }: { items: RunItem[]; onOpen: (id: string) => void }) {
  return (
    <div className="page-stack runs-quiet" data-testid="runs-page">
      <PhosphorRuns items={items} onOpen={onOpen} />
    </div>
  );
}

function Cockpit({ state }: { state: DashState }) {
  const councilView = useMemo(
    () => normalizeCouncilView(state.council as Record<string, unknown> | undefined),
    [state.council],
  );
  const stress = useMemo(() => deriveColonyStress(state, councilView), [state, councilView]);
  const pressureItems = councilView.guardians.map((g) => ({
    id: g.guardian_id,
    label: g.label,
    pressure: guardianPressureFromSeverity(g.severity),
    icon: guardianIconSrc(g.guardian_id),
    severity: g.severity,
  }));
  const councilPresent = councilView.present || Boolean(state.council?.present);
  const legacy = runUsesLegacyHierarchy(state);

  return (
    <>
      <section className="cc-hero" data-testid="cc-stress-zone">
        <GlowCard
          kicker="Command"
          title="Colony stress"
          summary="Weighted live fields only. Unknown domains excluded. Score never leaves the browser."
          testId="colony-stress"
          emphasis
        >
          <StressGauge stress={stress} />
        </GlowCard>
        <GlowCard
          kicker="Telemetry"
          title="Subsystem pressure"
          summary="Domains without trustworthy input stay UNKNOWN and do not pull the score toward zero."
          testId="subsystem-telemetry"
        >
          <SubsystemStrip domains={stress.domains} />
        </GlowCard>
      </section>

      <section className="cc-council" data-testid="cc-council-zone">
        {councilPresent ? (
          <>
            <GuardianCouncilPanel state={state} />
            {pressureItems.length > 0 ? (
              <GlowCard
                kicker="Guardian pressure"
                title="Severity bars"
                summary="Display-only bars from guardian severity. Not a second stress score."
                testId="guardian-pressure-card"
              >
                <GuardianPressureBars items={pressureItems} />
              </GlowCard>
            ) : null}
          </>
        ) : legacy ? (
          <GlowCard
            kicker="Strategy system"
            title="Legacy hierarchy"
            summary="This historical run used Grand / Commander before Guardian Council."
            testId="guardian-council-absent"
          >
            <p className="dim" data-testid="council-legacy">
              LEGACY / HISTORICAL: Grand and Commander recorded on this run.
            </p>
          </GlowCard>
        ) : (
          <GlowCard
            kicker="Strategy system"
            title="Guardian Council"
            summary="No current Council cycle for this run. Identities remain the live strategy roster."
            testId="guardian-council-absent"
          >
            <p className="dim" data-testid="council-absent">
              NO CURRENT COUNCIL CYCLE
            </p>
            <div className="guardian-idle-grid" data-testid="guardian-idle-grid" aria-label="Guardian identities">
              {GUARDIAN_FIXTURE_IDS.map((id) => (
                  <article key={id} className="guardian-idle" data-testid={`guardian-card-${id}`} data-guardian-id={id}>
                    <img
                      src={guardianIconSrc(id)}
                      alt=""
                      className="guardian-icon"
                      width={28}
                      height={28}
                      data-testid={`guardian-icon-${id}`}
                    />
                    <div>
                      <strong>{id.replaceAll("_", " ")}</strong>
                      <p className="dim">{id}</p>
                    </div>
                  </article>
                ))}
            </div>
          </GlowCard>
        )}
      </section>
    </>
  );
}

/** HUD cockpit — stress + Council. Alias kept for existing tests. */
export function CommandCenter({ state }: { state: DashState }) {
  return (
    <div className="command-center" data-testid="command-center-revamp">
      <Cockpit state={state} />
      <OverviewBrief state={state} />
    </div>
  );
}

/** Overview: summaries only — Feed owns detailed events. */
export function OverviewPage({ state }: { state: DashState; diagnosticsOpen?: boolean }) {
  return (
    <div className="command-center overview-cockpit" data-testid="overview-page">
      <Cockpit state={state} />
      <OverviewBrief state={state} />
    </div>
  );
}
