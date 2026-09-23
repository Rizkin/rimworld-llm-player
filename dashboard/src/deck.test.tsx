import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SeverityRail } from "./components";
import { CommandCenter, DialogsPage, StrategyPage, SystemPage } from "./pages";
import { emptyState, parseRoute } from "./model";
import type { DashState } from "./types";

const CARDS = ["colony", "concerns", "layers", "plan", "alerts", "timeline", "colonists", "trends", "system", "dialogs", "ai-chain"];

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
  it("renders the main cards on empty data", () => {
    const html = renderToStaticMarkup(<CommandCenter state={emptyState} />);
    for (const card of CARDS) {
      expect(html).toContain(`data-card="${card}"`);
    }
    expect(html).toContain("No colony snapshot is loaded");
    expect(html).toContain("No active concerns");
    expect(html).toContain("No objectives recorded");
    expect(html).toContain("No actions recorded");
    expect(html).toContain("NOT INSTRUMENTED");
    expect(html).toContain("not instrumented");
    expect(html).toContain("not recorded");
  });

  it("shows staleness when the snapshot is old", () => {
    const html = renderToStaticMarkup(
      <CommandCenter
        state={withPatch({
          run: { ...emptyState.run, run_id: "run-1", badge: "GAME_DISCONNECTED" },
          game: { ...emptyState.game, snapshot_stale: true, snapshot_age_seconds: 90 },
        })}
      />,
    );
    expect(html).toContain("snapshot is stale");
    expect(html).toContain("GAME_DISCONNECTED");
  });

  it("renders a critical concern as P0", () => {
    const html = renderToStaticMarkup(
      <CommandCenter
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
              controller_response: "Food reflexes stay eligible.",
            },
          ],
        })}
      />,
    );
    expect(html).toContain("P0");
    expect(html).toContain("CRITICAL");
    expect(html).toContain("Food buffer low");
    expect(html).toContain("Reflex");
  });

  it("renders the blocking dialog card and dialogs page", () => {
    const home = renderToStaticMarkup(<CommandCenter state={emptyState} />);
    const page = renderToStaticMarkup(<DialogsPage state={emptyState} />);
    expect(home).toContain("data-card=\"dialogs\"");
    expect(page).toContain("NOT INSTRUMENTED");
    expect(page).toContain("Blocking Dialog Manager is not instrumented");
    expect(page).toContain("No dialog events are stored.");
  });

  it("renders strategy and system shells", () => {
    const strategy = renderToStaticMarkup(<StrategyPage state={emptyState} />);
    const system = renderToStaticMarkup(<SystemPage state={emptyState} />);
    expect(strategy).toContain("data-card=\"plan\"");
    expect(strategy).toContain("data-card=\"ai-chain\"");
    expect(strategy).toContain("data-card=\"personality\"");
    expect(strategy).toContain("data-card=\"cadence\"");
    expect(strategy).toContain("data-card=\"intelligence-overview\"");
    expect(strategy).toContain("data-card=\"intelligence-swot\"");
    expect(strategy).toContain("data-card=\"intelligence-capability\"");
    expect(strategy).toContain("AI PERSONALITY");
    expect(strategy).toContain("AI CADENCE");
    expect(strategy).toContain("Grand → Commander → Needle → Reflex");
    expect(system).toContain("Last AI latency not recorded");
    expect(system).toContain("cannot draft, build, or call RIMAPI");
  });

  it("renders intelligence UNKNOWN labels without inventing zeros", () => {
    const html = renderToStaticMarkup(<StrategyPage state={emptyState} />);
    expect(html).toContain("NO_DATA");
    expect(html).toContain("Combat remains FROZEN");
    expect(html).not.toContain("food_days\":0");
  });

  it("renders a readable AI handoff chain from ledger fields", () => {
    const html = renderToStaticMarkup(
      <CommandCenter
        state={withPatch({
          doctrine: {
            ...emptyState.doctrine,
            present: true,
            title: "Survive the frost",
            summary: "Hold food and heat.",
            goal: "Food buffer",
            constraints: ["No raid bait"],
            objectives: ["Food buffer", "Warm beds"],
            status: "ACTIVE",
            next_review: "planned end tick 120000",
            risks: [],
            personality: "Survivalist",
          },
          epoch: {
            ...emptyState.epoch,
            present: true,
            title: "Epoch day 0–2",
            summary: "Personality change forced a new window.",
            goal: "Stabilize meals",
            status: "OPEN",
            next_review: "planned end day 0–2",
            needle_focus: "Cook and haul food",
            constraints: [],
            risks: [],
            objectives: ["Stabilize meals"],
            personality: "Survivalist",
            window: "day 0–2",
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
    expect(html).toContain("data-card=\"ai-chain\"");
    expect(html).toContain("Thesis: Survive the frost.");
    expect(html).toContain("Status: ACTIVE");
    expect(html).toContain("Epoch objective: Stabilize meals");
    expect(html).toContain("Why it changed: Personality change forced a new window.");
    expect(html).toContain("Last chosen tool was increase_meal_production");
    expect(html).toContain("Validator recorded result accepted.");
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

  it("maps deck routes", () => {
    expect(parseRoute("/").page).toBe("live");
    expect(parseRoute("/strategy").page).toBe("strategy");
    expect(parseRoute("/colonists").page).toBe("colonists");
    expect(parseRoute("/timeline").page).toBe("timeline");
    expect(parseRoute("/system").page).toBe("system");
    expect(parseRoute("/runs").page).toBe("runs");
    expect(parseRoute("/dialogs").page).toBe("dialogs");
    expect(parseRoute("/run/abc-1")).toEqual({ page: "live", runId: "abc-1" });
  });
});
