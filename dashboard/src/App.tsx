import { useEffect, useState } from "react";
import { SeverityRail, StatusPill } from "./components";
import { connectLiveSocket } from "./liveSocket";
import { activeLayerName, emptyState, normalizeState, num, pagePath, parseRoute, runMode, threatLabel } from "./model";
import { ColonistsPage, CommandCenter, DialogsPage, RunsPage, StrategyPage, SystemPage, TimelinePage } from "./pages";
import type { DashState, Page, RunItem } from "./types";

const NAV: { page: Page; label: string }[] = [
  { page: "live", label: "Command" },
  { page: "strategy", label: "Strategy" },
  { page: "colonists", label: "Colonists" },
  { page: "timeline", label: "Timeline" },
  { page: "dialogs", label: "Dialogs" },
  { page: "system", label: "System" },
  { page: "runs", label: "Runs" },
];

function modeTone(mode: string): string {
  if (mode === "emergency") return "red";
  if (mode === "paused") return "amber";
  if (mode === "review") return "violet";
  return "teal";
}

/** API path for the selected route. Archived /run/:id never uses /live (E028–E029). */
export function dashboardFetchPath(runId: string | null): string {
  return runId ? `/api/dashboard/runs/${encodeURIComponent(runId)}` : "/api/dashboard/live";
}

export function App() {
  const [route, setRoute] = useState(() => parseRoute(window.location.pathname));
  const [state, setState] = useState<DashState>(emptyState);
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  function go(path: string) {
    if (window.location.pathname !== path) window.history.pushState(null, "", path);
    setRoute(parseRoute(path));
  }

  useEffect(() => {
    const onPop = () => setRoute(parseRoute(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    let stop = false;
    const load = async () => {
      try {
        const path = dashboardFetchPath(route.runId);
        const response = await fetch(path);
        if (!response.ok) throw new Error(`dashboard ${response.status}`);
        const body = normalizeState((await response.json()) as Partial<DashState>);
        if (!stop) {
          setState(body);
          setError(null);
        }
      } catch (exc) {
        if (!stop) setError(exc instanceof Error ? exc.message : "dashboard unreachable");
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 2000);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, [route.runId]);

  useEffect(() => {
    // Archived run views must not keep a live WebSocket (E026–E029).
    if (route.runId) return;
    const handle = connectLiveSocket(
      {
        onData: (data) => setState(normalizeState(data as Partial<DashState>)),
      },
      {
        host: window.location.host,
        secure: window.location.protocol === "https:",
      },
    );
    return () => handle.close();
  }, [route.runId]);

  useEffect(() => {
    if (route.page !== "runs") return;
    void fetch("/api/dashboard/runs")
      .then((response) => response.json())
      .then((body: RunItem[]) => setRuns(body))
      .catch(() => setRuns([]));
  }, [route.page]);

  const game = state.game;
  const speed = game.paused ? "paused" : game.speed === null ? "—" : `x${game.speed}`;
  const mode = runMode(state);
  const story = [state.run.storyteller, state.run.difficulty].filter(Boolean).join(" · ");
  const dataHealth = state.data_health?.status;
  const healthBanner =
    dataHealth === "DATA_ERROR" || dataHealth === "DB_MISMATCH" || dataHealth === "DASHBOARD_DB_MISMATCH" || dataHealth === "DEGRADED"
      ? state.data_health.note || state.controller.note || `Dashboard data health: ${dataHealth}`
      : null;

  return (
    <div className="shell">
      <header className="mast">
        <div className="mast-row">
          <div className="strip-item brand">
            <span className="mark" aria-hidden="true" />
            <span>
              <span className="micro">RimWorld AFK</span>
              <strong>OPERATIONS DECK</strong>
            </span>
          </div>
          <div className="strip-item" data-testid="status-run-id">
            <span className="micro">Run id</span>
            <strong title={state.run.run_id ?? undefined}>{state.run.run_id ? state.run.run_id.slice(0, 8) : "—"}</strong>
          </div>
          <div className="strip-item">
            <span className="micro">Run</span>
            <StatusPill tone={["LIVE", "RUNNING"].includes(state.run.badge) ? "teal" : state.run.badge === "NO_RUN" ? "blue" : "amber"} title="Ledger run status">
              {state.run.badge}
            </StatusPill>
          </div>
          <div className="strip-item" data-testid="status-day-tick">
            <span className="micro">Day / tick</span>
            <strong>
              {game.day ?? "—"} <span className="dim">/ {game.game_tick ?? "—"}</span>
            </strong>
          </div>
          <div className="strip-item" title={story || "Storyteller not in the snapshot"}>
            <span className="micro">Storyteller</span>
            <strong>{story || "—"}</strong>
          </div>
          <div className="strip-item">
            <span className="micro">Personality</span>
            <strong>{state.doctrine.personality || state.epoch.personality || "—"}</strong>
          </div>
          <div className="strip-item" data-testid="status-active-layer">
            <span className="micro">Active layer</span>
            <strong>{activeLayerName(state)}</strong>
          </div>
          <div className="strip-item" data-testid="status-mode">
            <span className="micro">Mode</span>
            <StatusPill tone={modeTone(mode)}>{mode}</StatusPill>
          </div>
          <div className="strip-item" data-testid="status-food">
            <span className="micro">Food days</span>
            <strong>{num(game.food_days)}</strong>
          </div>
          <div className="strip-item" data-testid="status-population">
            <span className="micro">Population</span>
            <strong>{game.population ?? "—"}</strong>
          </div>
          <div className="strip-item" data-testid="status-threat">
            <span className="micro">Threat</span>
            <strong>{threatLabel(state)}</strong>
          </div>
          <div className="strip-item">
            <span className="micro">Dialog</span>
            <StatusPill tone="amber" title={state.dialogs.note}>
              {state.dialogs.status.replaceAll("_", " ")}
            </StatusPill>
          </div>
          <div className="strip-item">
            <span className="micro">Speed</span>
            <strong>{speed}</strong>
          </div>
          <div className="strip-item" data-testid="status-stale">
            <span className="micro">Snapshot</span>
            <strong className={game.snapshot_stale ? "stale" : ""}>{game.snapshot_stale ? "stale" : "live"}</strong>
            <span className="dim">{state.run.ai_mode ?? "ai —"}</span>
          </div>
          <div className="strip-item" data-testid="status-intel">
            <span className="micro">Intel</span>
            <StatusPill
              tone={
                state.intelligence?.status === "OK"
                  ? "teal"
                  : state.intelligence?.status === "DATA_ERROR" || state.intelligence?.status === "DEGRADED"
                    ? "red"
                    : "amber"
              }
              title={state.intelligence?.truth_note ?? "Intelligence freshness"}
            >
              {state.intelligence?.freshness_label ?? "NO_DATA"}
            </StatusPill>
          </div>
        </div>
        <SeverityRail state={state} />
      </header>
      <nav className="nav" aria-label="Deck pages">
        {NAV.map((item) => {
          const path = pagePath(item.page, item.page === "live" ? route.runId : null);
          const current = route.page === item.page;
          return (
            <a key={item.page} href={path} aria-current={current ? "page" : undefined} onClick={(event) => { event.preventDefault(); go(path); }}>
              {item.label}
            </a>
          );
        })}
        {route.runId ? (
          <button type="button" onClick={() => go("/")}>
            Back to live
          </button>
        ) : null}
      </nav>
      {error ? <p className="banner stale">{error}</p> : null}
      {healthBanner ? <p className="banner stale" data-testid="data-health-banner">{healthBanner}</p> : null}
      {state.controller.note && state.controller.note !== healthBanner ? <p className="banner dim">{state.controller.note}</p> : null}
      {route.runId ? <p className="banner dim">Reading archived run {route.runId}. Still read only.</p> : null}
      {route.page === "live" ? <CommandCenter state={state} /> : null}
      {route.page === "strategy" ? <StrategyPage state={state} /> : null}
      {route.page === "colonists" ? <ColonistsPage people={state.colonists} /> : null}
      {route.page === "timeline" ? <TimelinePage state={state} /> : null}
      {route.page === "system" ? <SystemPage state={state} /> : null}
      {route.page === "runs" ? <RunsPage items={runs} onOpen={(id) => go(`/run/${encodeURIComponent(id)}`)} /> : null}
      {route.page === "dialogs" ? <DialogsPage state={state} /> : null}
    </div>
  );
}
