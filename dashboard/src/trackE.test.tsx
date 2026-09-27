import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { dashboardFetchPath } from "./App";
import { ActionFeed, AlertStack, SystemHealthCard } from "./components";
import { applyLiveTick, connectLiveSocket, liveWsUrl } from "./liveSocket";
import { emptyActionsMessage, emptyAlertsMessage, normalizeState, parseRoute, ragSummary, runMode } from "./model";
import { CommandCenter, FeedPage, RunsPage } from "./pages";
import {
  SECTION8_ARCHIVED_RUN_ID,
  SECTION8_LIVE_RUN_ID,
  section8ArchivedState,
  section8DataErrorState,
  section8InstrumentedDialogState,
  section8LiveState,
  section8Runs,
} from "./section8Fixture";

describe("Track E section-8 fixture reflection", () => {
  it("E002 maps all deck routes including /run/:id with legacy redirects", () => {
    expect(parseRoute("/").page).toBe("overview");
    expect(parseRoute("/strategy").page).toBe("overview");
    expect(parseRoute("/colonists").page).toBe("colony");
    expect(parseRoute("/timeline").page).toBe("feed");
    expect(parseRoute("/dialogs").page).toBe("feed");
    expect(parseRoute("/system")).toEqual({ page: "overview", runId: null, diagnostics: true });
    expect(parseRoute("/runs")).toEqual({ page: "feed", runId: null, feedFocus: "runs" });
    expect(parseRoute(`/run/${SECTION8_ARCHIVED_RUN_ID}`)).toEqual({
      page: "overview",
      runId: SECTION8_ARCHIVED_RUN_ID,
    });
  });

  it("E004–E006 /runs lists every fixture run and archived opens by id", () => {
    const html = renderToStaticMarkup(<RunsPage items={section8Runs} onOpen={() => undefined} />);
    expect(html).toContain(SECTION8_LIVE_RUN_ID.slice(0, 8));
    expect(html).toContain(SECTION8_ARCHIVED_RUN_ID.slice(0, 8));
    expect(html).toContain("LIVE");
    expect(html).toContain("FINISHED");
    expect(html).toContain("SURVIVAL_PASS");
    expect(dashboardFetchPath(SECTION8_ARCHIVED_RUN_ID)).toBe(
      `/api/dashboard/runs/${encodeURIComponent(SECTION8_ARCHIVED_RUN_ID)}`,
    );
    expect(dashboardFetchPath(null)).toBe("/api/dashboard/live");
  });

  it("E005–E015 live fixture shows status on Overview summaries; details on Feed; RAG on SystemHealthCard", () => {
    const state = section8LiveState();
    expect(state.run.badge).toBe("LIVE");
    expect(state.run.run_id).toBe(SECTION8_LIVE_RUN_ID);
    expect(state.game.day).toBe(0);
    expect(state.game.game_tick).toBe(250);
    expect(state.game.population).toBe(1);
    expect(state.game.food_days).toBe(2.5);
    expect(state.game.combat_phase).toBe("NO_THREAT");
    expect(state.game.paused).toBe(false);
    expect(state.game.snapshot_stale).toBe(false);
    expect(runMode(state)).toBe("normal");

    const home = renderToStaticMarkup(<CommandCenter state={state} />);
    expect(home).toContain("LEGACY");
    expect(home).toContain("Survive winter");
    expect(home).toContain("Cook");
    expect(home).not.toContain('data-card="concerns"');
    expect(home).not.toContain('data-card="timeline"');

    const feed = renderToStaticMarkup(<FeedPage state={state} />);
    expect(feed).toContain("set_draft");
    expect(feed).toContain("Starvation");
    expect(feed).toContain("Autosave-d");
    expect(feed).toContain("poll lagged");

    const system = renderToStaticMarkup(<SystemHealthCard state={state} />);
    expect(system).toContain(SECTION8_LIVE_RUN_ID);
    expect(system).toContain("Data health OK");
    expect(system).toContain("16L");
    expect(ragSummary(state.rag)).toBe("Grand SHADOW · Commander SHADOW · Needle OFF");
  });

  it("E007 feed action count matches fixture", () => {
    const state = section8LiveState();
    const html = renderToStaticMarkup(<FeedPage state={state} />);
    expect(state.actions).toHaveLength(1);
    expect(html).toContain("set_draft");
    expect(html).toContain("SUCCESS");
  });

  it("E016 NOT_INSTRUMENTED only when dialog rows absent; instrumented otherwise", () => {
    const empty = section8LiveState();
    expect(empty.dialogs.instrumented).toBe(false);
    expect(empty.dialogs.status).toBe("NOT_INSTRUMENTED");
    const hot = section8InstrumentedDialogState();
    expect(hot.dialogs.instrumented).toBe(true);
    expect(hot.dialogs.status).toBe("DETECTED");
    const html = renderToStaticMarkup(<FeedPage state={hot} />);
    expect(html).toContain("DETECTED");
    expect(html).not.toContain("NOT INSTRUMENTED");
  });

  it("E017 DATA_ERROR is not rendered as no alerts / no actions", () => {
    const state = section8DataErrorState();
    expect(emptyAlertsMessage(state)).toContain("DATA_ERROR");
    expect(emptyActionsMessage(state)).toContain("DATA_ERROR");
    expect(emptyAlertsMessage(state)).not.toBe("No alerts in the ledger.");
    expect(emptyActionsMessage(state)).not.toBe("No actions recorded.");
    const alerts = renderToStaticMarkup(<AlertStack alerts={state.alerts} state={state} />);
    const actions = renderToStaticMarkup(<ActionFeed state={state} />);
    expect(alerts).toContain("DATA_ERROR");
    expect(actions).toContain("DATA_ERROR");
    expect(alerts).not.toContain("No alerts in the ledger.");
    expect(actions).not.toContain("No actions recorded.");
  });

  it("E018–E025 status fields match projection fixture", () => {
    const state = section8LiveState();
    expect(state.run.run_id).toBe(SECTION8_LIVE_RUN_ID);
    expect(state.game.day).toBe(0);
    expect(state.game.game_tick).toBe(250);
    expect(state.game.population).toBe(1);
    expect(state.game.food_days).toBe(2.5);
    expect(state.game.combat_phase).toBe("NO_THREAT");
    expect(state.controller.grand_strategy_phase).toBe("ACTIVE");
    expect(state.epoch.status).toBe("OPEN");
    expect(state.controller.needle_runtime).toBe("16L");
    expect(state.game.paused).toBe(false);
    expect(state.game.snapshot_stale).toBe(false);
  });

  it("E028–E029 archived fetch path stays on supplied run id", () => {
    const archived = section8ArchivedState();
    expect(archived.run.run_id).toBe(SECTION8_ARCHIVED_RUN_ID);
    expect(archived.run.badge).toBe("FINISHED");
    expect(archived.actions.map((a) => a.intent_id)).toEqual(["old-a"]);
    expect(archived.actions.map((a) => a.intent_id)).not.toContain("act-d1");
    expect(dashboardFetchPath(SECTION8_ARCHIVED_RUN_ID)).not.toBe("/api/dashboard/live");
    const liveTick = applyLiveTick(archived, { game: { game_tick: 999 } } as never, SECTION8_ARCHIVED_RUN_ID);
    expect(liveTick.game.game_tick).toBe(120000);
  });

  it("E026 WebSocket tick merge updates game_tick on live route only", () => {
    const live = section8LiveState();
    const next = applyLiveTick(live, { game: { game_tick: 400 } } as never, null);
    expect(next.game.game_tick).toBe(400);
  });
});

describe("Track E live socket reconnect", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("E027 reconnects after close until handle.close()", async () => {
    vi.useFakeTimers();
    const sockets: FakeSocket[] = [];
    class FakeSocket {
      static OPEN = 1;
      readyState = FakeSocket.OPEN;
      onopen: (() => void) | null = null;
      onclose: (() => void) | null = null;
      onerror: (() => void) | null = null;
      onmessage: ((event: MessageEvent) => void) | null = null;
      constructor(public url: string) {
        sockets.push(this);
        queueMicrotask(() => this.onopen?.());
      }
      close() {
        this.readyState = 3;
        this.onclose?.();
      }
    }
    const onData = vi.fn();
    const handle = connectLiveSocket(
      { onData },
      { host: "example.test", WebSocketImpl: FakeSocket as unknown as typeof WebSocket, reconnectMs: 100 },
    );
    expect(liveWsUrl("example.test")).toBe("ws://example.test/ws/live");
    expect(sockets).toHaveLength(1);
    sockets[0].onmessage?.({ data: JSON.stringify({ type: "live", data: { game: { game_tick: 301 } } }) } as MessageEvent);
    expect(onData).toHaveBeenCalledWith({ game: { game_tick: 301 } });
    sockets[0].close();
    await vi.advanceTimersByTimeAsync(100);
    expect(sockets.length).toBeGreaterThanOrEqual(2);
    handle.close();
    const afterClose = sockets.length;
    sockets[sockets.length - 1].close();
    await vi.advanceTimersByTimeAsync(500);
    expect(sockets.length).toBe(afterClose);
  });
});

describe("Track E normalize preserves data_health", () => {
  it("keeps DATA_ERROR through normalizeState", () => {
    const state = normalizeState(section8DataErrorState());
    expect(state.data_health.status).toBe("DATA_ERROR");
    expect(state.data_health.projection_errors[0].section).toBe("alerts");
  });
});

describe("P50-04 UNKNOWN vs 0 / NOT_RECORDED labels", () => {
  it("metricOrUnknown distinguishes NO_GRID UNKNOWN NOT_RECORDED and observed zero", async () => {
    const { metricOrUnknown } = await import("./model");
    expect(metricOrUnknown(null, "NO_GRID")).toBe("NO_GRID");
    expect(metricOrUnknown(null, "UNKNOWN")).toBe("UNKNOWN");
    expect(metricOrUnknown(null, "NOT_RECORDED")).toBe("NOT_RECORDED");
    expect(metricOrUnknown(0, "OK", 0)).toBe("0");
  });

  it("system card shows NOT_RECORDED for missing intelligence refresh", () => {
    const state = section8LiveState();
    const html = renderToStaticMarkup(<SystemHealthCard state={state} />);
    expect(html).toContain("data-testid=\"intelligence-refresh-ms\"");
    expect(html).toContain("NOT_RECORDED");
  });
});
