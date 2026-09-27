import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { silhouetteRoleFor, ColonistVisualCard } from "./colonistPresenter";
import { fixtureProviderCanonicalized } from "./councilFixtures";
import { emptyState, parseRoute } from "./model";
import { OverviewPage, FeedPage } from "./pages";
import { buildPhosphorRows, PhosphorFeed } from "./phosphorFeed";
import type { Colonist, DashState } from "./types";

function pawn(partial: Partial<Colonist>): Colonist {
  return {
    pawn_id: 1,
    name: "Ada",
    health: "ok",
    downed: false,
    bleeding: false,
    hunger: 0.7,
    rest: 0.5,
    mood: 0.6,
    current_job: null,
    drafted: false,
    weapon: null,
    traits: [],
    incapabilities: [],
    skills: ["Shooting 8", "Medicine 6", "Cooking 4"],
    stale: false,
    role: { primary_roles: ["Medic"], secondary_roles: [], explanation: [], suitability: {} },
    ownership: null,
    ...partial,
  };
}

describe("REVAMP-03 four-view IA", () => {
  it("maps seven legacy tabs into Overview / Colony / Feed (Runs folds into Feed)", () => {
    expect(parseRoute("/").page).toBe("overview");
    expect(parseRoute("/strategy").page).toBe("overview");
    expect(parseRoute("/system").diagnostics).toBe(true);
    expect(parseRoute("/colonists").page).toBe("colony");
    expect(parseRoute("/timeline").page).toBe("feed");
    expect(parseRoute("/dialogs").page).toBe("feed");
    expect(parseRoute("/runs")).toEqual({ page: "feed", runId: null, feedFocus: "runs" });
  });

  it("renders Overview cockpit with stress and ten Guardian cards", () => {
    const state: DashState = {
      ...emptyState,
      council: {
        ...emptyState.council!,
        ...fixtureProviderCanonicalized,
        present: true,
      } as DashState["council"],
    };
    const html = renderToStaticMarkup(<OverviewPage state={state} />);
    expect(html).toContain('data-testid="overview-page"');
    expect(html).toContain('data-testid="cc-stress-zone"');
    expect(html).not.toContain('data-testid="diagnostics-fold"');
    expect(html).toContain("guardian-hostile.svg");
    const cards = html.match(/data-guardian-id=/g) ?? [];
    expect(cards.length).toBe(10);
  });

  it("keeps MODEL_ORDER_CANONICALIZED cyan and historical labels on Overview", () => {
    const state: DashState = {
      ...emptyState,
      council: {
        ...emptyState.council!,
        ...fixtureProviderCanonicalized,
        present: true,
        model_order_status: "MODEL_ORDER_CANONICALIZED",
        historical: true,
        legacy_label: "LEGACY / HISTORICAL",
        grand_state: "LEGACY",
        commander_state: "DISABLED",
      } as DashState["council"],
    };
    const html = renderToStaticMarkup(<OverviewPage state={state} />);
    expect(html).toContain("MODEL_ORDER_CANONICALIZED");
    expect(html).toMatch(/tone-cyan[\s\S]*MODEL_ORDER_CANONICALIZED|MODEL_ORDER_CANONICALIZED[\s\S]*tone-cyan/);
    expect(html).toContain("LEGACY");
    expect(html).toContain("DISABLED");
  });

  it("builds phosphor feed rows with severity labels and ALREADY_SATISFIED grouping", () => {
    const state: DashState = {
      ...emptyState,
      timeline: [
        {
          event_id: "e1",
          game_tick: 100,
          category: "alert",
          title: "Fire",
          summary: "Kitchen fire",
          severity: "critical",
          actor: null,
          wall_time: null,
        },
        {
          event_id: "e2",
          game_tick: 99,
          category: "action",
          title: "ALREADY_SATISFIED",
          summary: "set_draft already true",
          severity: "INFO",
          actor: null,
          wall_time: null,
        },
        {
          event_id: "e3",
          game_tick: 98,
          category: "action",
          title: "ALREADY_SATISFIED",
          summary: "set_draft already true",
          severity: "INFO",
          actor: null,
          wall_time: null,
        },
      ],
      actions: [
        {
          intent_id: "i1",
          kind: "set_draft",
          result: "SUCCESS",
          target: "Ada",
          game_tick: 90,
          category: "action",
          source: "needle",
          priority: 1,
          semantic: "set_draft",
          created_at: null,
        },
      ],
      concerns: [
        {
          key: "food",
          title: "Food buffer low",
          severity: "critical",
          category: "food",
          summary: "0.2 days",
          first_seen_tick: 40,
          last_seen_tick: 40,
          controller_response: null,
        },
      ],
    };
    const rows = buildPhosphorRows(state);
    expect(rows.length).toBeGreaterThanOrEqual(2);
    const grouped = rows.find((r) => /ALREADY_SATISFIED/i.test(r.title));
    expect(grouped?.count).toBe(2);
    const html = renderToStaticMarkup(<PhosphorFeed state={state} />);
    expect(html).toContain("CRITICAL");
    expect(html).toContain("set_draft");
    expect(html).toContain("×2");
    expect(html).toContain('data-testid="phosphor-feed"');
    expect(html).toContain(">COUNCIL<");
    expect(html).toContain(">OPENROUTER<");
    expect(html).toContain(">NEEDLE<");
    const feedPage = renderToStaticMarkup(<FeedPage state={state} />);
    expect(feedPage).toContain("phosphor-feed");
    expect(feedPage).toContain("phosphor-runs");
    expect(feedPage).toContain("feed-dual-grid");
    expect(feedPage).toContain("Food buffer low");
    const overview = renderToStaticMarkup(<OverviewPage state={state} />);
    expect(overview).not.toContain("Food buffer low");
  });

  it("emits OpenRouter + Needle local rows from council cycle fields", () => {
    const state: DashState = {
      ...emptyState,
      council: {
        ...emptyState.council!,
        present: true,
        status_label: "ACTIVE",
        cycle_id: "cyc-1",
        directive_id: "dir-1",
        strategic_intent: "Hold food",
        install_source: "PROVIDER",
        model_order_status: "ACCEPTED",
        needle_source: "GUARDIAN_COUNCIL",
        needle_source_id: "dir-1",
        openrouter: {
          present: true,
          model: "qwen/qwen3.7-flash",
          logical_call_id: "call-1",
          input_tokens: 10,
          output_tokens: 20,
          total_tokens: 30,
          reported_cost_usd: 0.001,
          provider_success: true,
          request: { text: '{"model":"qwen"}', size: 16, sha256: "abc123def456", truncated: false },
          response: { text: '{"ok":true}', size: 10, sha256: "fed321cba987", truncated: false },
          parsed_summary: "schema_valid=true · order=ACCEPTED",
          product_summary: "install PROVIDER · directive dir-1",
          request_persisted: false,
        },
      },
    };
    const rows = buildPhosphorRows(state);
    expect(rows.some((r) => r.source === "openrouter" && r.title.includes("request"))).toBe(true);
    expect(rows.some((r) => r.source === "openrouter" && r.title.includes("response"))).toBe(true);
    expect(rows.some((r) => r.source === "needle" && /local decision/i.test(r.title))).toBe(true);
    expect(rows.some((r) => r.source === "needle" && /openrouter/i.test(r.title))).toBe(false);
    const html = renderToStaticMarkup(<PhosphorFeed state={state} />);
    expect(html).toContain("OpenRouter request");
    expect(html).toContain("Needle local decision");
    expect(html).toContain(">OPENROUTER<");
  });

  it("never collapses MODEL_RESULT_INVALID or OPENROUTER_BUDGET_BLOCKED rows", () => {
    const state: DashState = {
      ...emptyState,
      timeline: [
        {
          event_id: "a",
          game_tick: 1,
          category: "action",
          title: "MODEL_RESULT_INVALID",
          summary: "bad schema",
          severity: "WARNING",
          actor: null,
          wall_time: null,
        },
        {
          event_id: "b",
          game_tick: 1,
          category: "action",
          title: "MODEL_RESULT_INVALID",
          summary: "bad schema",
          severity: "WARNING",
          actor: null,
          wall_time: null,
        },
        {
          event_id: "c",
          game_tick: 1,
          category: "system",
          title: "OPENROUTER_BUDGET_BLOCKED",
          summary: "budget",
          severity: "WARNING",
          actor: null,
          wall_time: null,
        },
        {
          event_id: "d",
          game_tick: 1,
          category: "system",
          title: "OPENROUTER_BUDGET_BLOCKED",
          summary: "budget",
          severity: "WARNING",
          actor: null,
          wall_time: null,
        },
      ],
    };
    const rows = buildPhosphorRows(state);
    expect(rows.filter((r) => r.title === "MODEL_RESULT_INVALID")).toHaveLength(2);
    expect(rows.filter((r) => r.title === "OPENROUTER_BUDGET_BLOCKED")).toHaveLength(2);
  });

  it("uses colonist-fallback.svg FIXED_FALLBACK with onError target", () => {
    expect(silhouetteRoleFor(pawn({ role: { primary_roles: ["Medic"], secondary_roles: [], explanation: [], suitability: {} } }))).toBe(
      "medic",
    );
    expect(silhouetteRoleFor(pawn({ drafted: true, role: { primary_roles: [], secondary_roles: [], explanation: [], suitability: {} } }))).toBe(
      "fighter",
    );
    const html = renderToStaticMarkup(<ColonistVisualCard pawn={pawn({})} />);
    expect(html).toContain('data-portrait="FIXED_FALLBACK"');
    expect(html).toContain("/assets/colonists/colonist-fallback.svg");
    expect(html).not.toContain("pawn-default.svg");
    expect(html).not.toContain("PORTRAIT_SOURCE");
    expect(html).toContain("data-silhouette=\"medic\"");
    expect(html).toContain("Medicine 6");
    expect(html).toContain("<img");
    const three = renderToStaticMarkup(
      <>
        <ColonistVisualCard pawn={pawn({ pawn_id: 1, name: "A" })} />
        <ColonistVisualCard pawn={pawn({ pawn_id: 2, name: "B" })} />
        <ColonistVisualCard pawn={pawn({ pawn_id: 3, name: "C" })} />
      </>,
    );
    expect(three.match(/data-portrait="FIXED_FALLBACK"/g)?.length).toBe(3);
  });

  it("shows idle 10-guardian identities when council cycle absent", () => {
    const html = renderToStaticMarkup(<OverviewPage state={emptyState} />);
    expect(html).toContain("NO CURRENT COUNCIL CYCLE");
    expect(html).toContain('data-testid="guardian-idle-grid"');
    expect(html.match(/data-testid="guardian-card-/g)?.length).toBe(10);
    expect(html).toContain("HOSTILE_DEFENSE");
    expect(html).toContain("guardian-hostile.svg");
  });
});
