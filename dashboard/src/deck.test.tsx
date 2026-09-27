import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SeverityRail } from "./components";
import { CommandCenter, FeedPage, OverviewPage } from "./pages";
import { emptyState, parseRoute } from "./model";
import type { DashState } from "./types";

const OVERVIEW_CARDS = ["colony-stress", "subsystem-telemetry", "concern-counts", "needle-summary"];

function withPatch(patch: Partial<DashState>): DashState {
  return {
    ...emptyState,
    ...patch,
    run: { ...emptyState.run, ...patch.run },
    game: { ...emptyState.game, ...patch.game },
    doctrine: { ...emptyState.doctrine, ...patch.doctrine },
    dialogs: { ...emptyState.dialogs, ...patch.dialogs },
  };
}

describe("operations deck", () => {
  it("renders Overview summaries without detailed concern/timeline cards", () => {
    const html = renderToStaticMarkup(<CommandCenter state={emptyState} />);
    for (const card of OVERVIEW_CARDS) {
      expect(html).toContain(`data-card="${card}"`);
    }
    expect(html).not.toContain('data-card="concerns"');
    expect(html).not.toContain('data-card="timeline"');
    expect(html).not.toContain('data-card="dialogs"');
    expect(html).toContain("NO CURRENT COUNCIL CYCLE");
    expect(html).not.toContain("Grand → Commander → Needle → Reflex");
  });

  it("shows staleness banner fields via stress zone when snapshot is old", () => {
    const html = renderToStaticMarkup(
      <CommandCenter
        state={withPatch({
          run: { ...emptyState.run, run_id: "run-1", badge: "GAME_DISCONNECTED" },
          game: { ...emptyState.game, snapshot_stale: true, snapshot_age_seconds: 90 },
        })}
      />,
    );
    expect(html).toContain('data-testid="command-center-revamp"');
    expect(html).toContain('data-card="colony-stress"');
    expect(html).toContain("NO CURRENT COUNCIL CYCLE");
  });

  it("keeps Feed as the only detailed concern home", () => {
    const concern = {
      key: "food",
      title: "Food buffer low",
      severity: "critical",
      category: "food",
      summary: "Current food buffer is 0.2 days.",
      first_seen_tick: 40,
      last_seen_tick: 40,
      controller_response: "Food reflexes stay eligible.",
    };
    const state = withPatch({ concerns: [concern] });
    const overview = renderToStaticMarkup(<OverviewPage state={state} />);
    const feed = renderToStaticMarkup(<FeedPage state={state} />);
    expect(overview).toContain("Critical");
    expect(overview).not.toContain("Food buffer low");
    expect(overview).not.toContain('data-card="concerns"');
    expect(feed).toContain("Food buffer low");
    expect(feed).toContain("CRITICAL");
    expect(feed).toContain("REFLEX");
  });

  it("renders Council chain on current Council fixture, not Grand Strategist", () => {
    const html = renderToStaticMarkup(
      <OverviewPage
        state={withPatch({
          run: { ...emptyState.run, run_id: "run-council", badge: "RUNNING" },
          council: {
            ...emptyState.council!,
            present: true,
            status_label: "ACTIVE",
            directive_id: "dir-1",
            strategic_intent: "Hold food",
            install_source: "PROVIDER",
          },
        })}
      />,
    );
    expect(html).toContain("Council → Directive → Needle → ActionExecutor");
    expect(html).not.toContain("Grand Strategist");
    expect(html).not.toContain("Grand → Commander → Needle → Reflex");
  });

  it("may render LEGACY Grand/Commander only for historical legacy hierarchy runs", () => {
    const html = renderToStaticMarkup(
      <OverviewPage
        state={withPatch({
          run: { ...emptyState.run, run_id: "run-legacy", badge: "FINISHED" },
          doctrine: {
            ...emptyState.doctrine,
            present: true,
            title: "Survive the frost",
            summary: "Hold food and heat.",
            goal: "Food buffer",
            status: "ACTIVE",
          },
          epoch: {
            ...emptyState.epoch,
            present: true,
            title: "Epoch day 0–2",
            summary: "Personality change forced a new window.",
            goal: "Stabilize meals",
            status: "OPEN",
          },
        })}
      />,
    );
    expect(html).toContain("LEGACY");
    expect(html).toContain("Grand Strategist");
    expect(html).toContain("Commander");
  });

  it("renders a readable Council handoff chain from ledger fields", () => {
    const html = renderToStaticMarkup(
      <CommandCenter
        state={withPatch({
          run: { ...emptyState.run, run_id: "run-1", badge: "RUNNING" },
          council: {
            ...emptyState.council!,
            present: true,
            directive_id: "dir-frost",
            strategic_intent: "Survive the frost",
            status_label: "ACTIVE",
            install_source: "PROVIDER",
          },
          planner: {
            ...emptyState.planner,
            accepted_summary: "Last chosen tool was increase_meal_production with no arguments.",
            rejected_summary: "Validator recorded result accepted.",
            result: "accepted",
            planner_route: "needle",
          },
          actions: [
            {
              intent_id: "n1",
              kind: "set_work_priority",
              result: "SUCCESS",
              target: null,
              game_tick: 100,
              category: null,
              source: "planner:needle",
              priority: 8,
              semantic: "set_work_priority",
              created_at: null,
            },
            {
              intent_id: "r1",
              kind: "undraft",
              result: "SUCCESS",
              target: "pawn-1",
              game_tick: 90,
              category: null,
              source: "reflexes",
              priority: 1,
              semantic: "undraft",
              created_at: null,
            },
          ],
        })}
      />,
    );
    expect(html).toContain('data-card="ai-chain"');
    expect(html).toContain("Guardian Council");
    expect(html).toContain("Five-Day Directive");
    expect(html).toContain("Last chosen tool was increase_meal_production");
    expect(html).toContain("Last P1 reflex intent was undraft");
    expect(html).not.toContain("SECRET_CHAIN_OF_THOUGHT");
  });

  it("keeps severity lamps dark until the ledger supports them", () => {
    const empty = renderToStaticMarkup(<SeverityRail state={emptyState} />);
    expect(empty).toContain("Severity unknown");
    expect(empty).toContain('data-lamp="SAFE" data-lit="false"');
    expect(empty).toContain('data-lamp="BLOCKED" data-lit="false"');
    expect(empty).toContain('data-lamp="CRITICAL" data-lit="false"');

    const stale = renderToStaticMarkup(
      <SeverityRail
        state={withPatch({
          run: { ...emptyState.run, run_id: "run-1", badge: "GAME_DISCONNECTED" },
          game: { ...emptyState.game, snapshot_stale: true },
        })}
      />,
    );
    expect(stale).toContain('data-lamp="WATCH" data-lit="true"');
    expect(stale).toContain('data-lamp="SAFE" data-lit="false"');

    const critical = renderToStaticMarkup(
      <SeverityRail
        state={withPatch({
          concerns: [
            {
              key: "food",
              title: "Food buffer low",
              severity: "critical",
              category: "food",
              summary: "Current food buffer is 0.2 days.",
              first_seen_tick: 40,
              last_seen_tick: 40,
              controller_response: null,
            },
          ],
        })}
      />,
    );
    expect(critical).toContain('data-lamp="CRITICAL" data-lit="true"');

    const clear = renderToStaticMarkup(
      <SeverityRail
        state={withPatch({
          run: { ...emptyState.run, run_id: "run-clear", badge: "RUNNING" },
          game: { ...emptyState.game, snapshot_stale: false, combat_phase: "NO_THREAT" },
        })}
      />,
    );
    expect(clear).toContain('data-lamp="SAFE" data-lit="true"');
  });

  it("maps deck routes to four primary views with legacy redirects", () => {
    expect(parseRoute("/").page).toBe("overview");
    expect(parseRoute("/strategy")).toEqual({ page: "overview", runId: null });
    expect(parseRoute("/colonists")).toEqual({ page: "colony", runId: null });
    expect(parseRoute("/timeline")).toEqual({ page: "feed", runId: null });
    expect(parseRoute("/dialogs")).toEqual({ page: "feed", runId: null });
    expect(parseRoute("/system")).toEqual({ page: "overview", runId: null, diagnostics: true });
    expect(parseRoute("/runs")).toEqual({ page: "feed", runId: null, feedFocus: "runs" });
    expect(parseRoute("/colony").page).toBe("colony");
    expect(parseRoute("/feed").page).toBe("feed");
    expect(parseRoute("/feed", "#runs")).toEqual({ page: "feed", runId: null, feedFocus: "runs" });
    expect(parseRoute("/run/abc-1")).toEqual({ page: "overview", runId: "abc-1" });
  });
});
