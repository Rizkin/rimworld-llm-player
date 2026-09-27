import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  NOT_AVAILABLE,
  buildWhyDirective,
  normalizeCouncilView,
  orderStatusCaption,
} from "./council";
import {
  COUNCIL_UI_FIXTURES,
  fixtureBaseline,
  fixtureHistorical,
  fixtureProviderCanonicalized,
  fixtureUnknownCoverage,
} from "./councilFixtures";
import { GuardianCouncilPanel } from "./councilPanel";
import { emptyState } from "./model";
import { OverviewPage } from "./pages";
import type { DashState } from "./types";

function withCouncil(fixture: typeof fixtureProviderCanonicalized): DashState {
  return {
    ...emptyState,
    run: { ...emptyState.run, run_id: fixture.run_id ?? "run-council-ui", badge: "RUNNING" },
    council: {
      ...emptyState.council!,
      ...fixture,
      guardians: fixture.guardians as unknown as Array<Record<string, unknown>>,
      corrections: fixture.corrections as unknown as Array<Record<string, unknown>>,
      cycles: fixture.cycles as unknown as Array<Record<string, unknown>>,
    },
  };
}

describe("Guardian Council UI fixtures", () => {
  it("builds Why this directive from persisted fields only", () => {
    const why = buildWhyDirective(fixtureProviderCanonicalized);
    expect(why.map((r) => r.key)).toEqual([
      "top_risk",
      "top_objective",
      "material_conflict",
      "order_canonicalized",
      "install_source",
      "needle_status",
    ]);
    expect(why.find((r) => r.key === "order_canonicalized")?.value).toContain("YES");
    expect(why.find((r) => r.key === "order_canonicalized")?.value).toContain("MODEL_ORDER_CANONICALIZED");
    expect(why.find((r) => r.key === "install_source")?.value).toBe("PROVIDER");
  });

  it("shows NOT AVAILABLE for missing Why fields", () => {
    const why = buildWhyDirective(fixtureUnknownCoverage);
    expect(why.find((r) => r.key === "top_risk")?.value).toBe(NOT_AVAILABLE);
    expect(why.find((r) => r.key === "top_objective")?.value).toBe(NOT_AVAILABLE);
    expect(why.find((r) => r.key === "material_conflict")?.value).toBe(NOT_AVAILABLE);
    expect(why.find((r) => r.key === "order_canonicalized")?.value).toBe(NOT_AVAILABLE);
    expect(why.find((r) => r.key === "install_source")?.value).toBe("PROVIDER");
    expect(why.find((r) => r.key === "needle_status")?.value).toBe("linked:council-dir-001");
  });

  it("normalizes lane-B API nested why_this_directive and order_comparison", () => {
    const view = normalizeCouncilView({
      present: true,
      strategy_system: "GUARDIAN_COUNCIL",
      view_label: "HISTORICAL",
      install_source: "PROVIDER",
      needle: { strategy_source: "GUARDIAN_COUNCIL", strategy_source_id: "dir-b" },
      why_this_directive: {
        highest_priority_risk: "raid inbound",
        top_selected_objective: "food.meals.secure",
        material_conflict: "steel contested",
        order_canonicalized: true,
        model_order_status: "MODEL_ORDER_CANONICALIZED",
        install_source: "PROVIDER",
        needle_status: "linked:dir-b",
      },
      order_comparison: {
        model_order_status: "MODEL_ORDER_CANONICALIZED",
        model_requested_order: ["med.reserve.hold", "food.meals.secure"],
        effective_compiled_order: ["food.meals.secure", "med.reserve.hold"],
        corrections: [
          {
            objective_id: "food.meals.secure",
            model_requested_index: 2,
            effective_compiled_index: 1,
            reason: "tier",
          },
        ],
      },
      model_order_status: "NOT AVAILABLE",
      model_requested_order: "NOT AVAILABLE",
      guardians: [],
    });
    expect(view.historical).toBe(true);
    expect(view.top_risk).toBe("raid inbound");
    expect(view.top_objective).toBe("food.meals.secure");
    expect(view.model_order_status).toBe("MODEL_ORDER_CANONICALIZED");
    expect(view.model_requested_order).toEqual(["med.reserve.hold", "food.meals.secure"]);
    expect(view.effective_compiled_order).toEqual(["food.meals.secure", "med.reserve.hold"]);
    expect(view.corrections).toHaveLength(1);
    const why = buildWhyDirective(view);
    expect(why.find((r) => r.key === "order_canonicalized")?.value).toContain("YES");
    expect(why.find((r) => r.key === "needle_status")?.value).toBe("linked:dir-b");
  });

  it("treats MODEL_ORDER_CANONICALIZED as success not fallback", () => {
    expect(orderStatusCaption("MODEL_ORDER_CANONICALIZED")).toContain("Success");
    expect(orderStatusCaption("MODEL_ORDER_CANONICALIZED")).toMatch(/not a provider fallback/i);
    const html = renderToStaticMarkup(
      <GuardianCouncilPanel state={withCouncil(fixtureProviderCanonicalized)} embedded={fixtureProviderCanonicalized} />,
    );
    expect(html).toContain("MODEL_ORDER_CANONICALIZED");
    expect(html).toContain("Success — not a fallback");
    expect(html).toContain("food.meals.secure");
    expect(html).toContain("med.reserve.hold");
    expect(html).toContain('data-testid="order-requested"');
    expect(html).toContain('data-testid="order-compiled"');
  });

  it("does not present BASELINE as Qwen success", () => {
    const html = renderToStaticMarkup(
      <GuardianCouncilPanel state={withCouncil(fixtureBaseline)} embedded={fixtureBaseline} />,
    );
    expect(html).toContain("BASELINE_SURVIVAL");
    expect(html).toContain("Not a Qwen success");
    expect(html).toContain("baseline fallback");
    expect(html).not.toContain("Qwen provider success");
  });

  it("labels historical cycles and renders ten guardian cards", () => {
    const html = renderToStaticMarkup(
      <GuardianCouncilPanel state={withCouncil(fixtureHistorical)} embedded={fixtureHistorical} />,
    );
    expect(html).toContain("HISTORICAL");
    expect(html).toContain('data-testid="council-why"');
    expect(html).toContain('data-testid="council-authority"');
    expect(html).toContain("HOSTILE_DEFENSE");
    expect(html).toContain("PROSPERITY_DEVELOPMENT");
    expect(html.match(/data-testid="guardian-card-/g)?.length).toBe(10);
    expect(html).toContain("/assets/hud/guardians/guardian-hostile.svg");
    expect(html).toContain("/assets/hud/guardians/guardian-prosperity.svg");
    expect(html).toContain('data-testid="council-why-rail"');
    expect(html).toContain('data-testid="council-needle"');
  });

  it("treats MODEL_ORDER_CANONICALIZED tone as cyan informational", () => {
    const html = renderToStaticMarkup(
      <GuardianCouncilPanel state={withCouncil(fixtureProviderCanonicalized)} embedded={fixtureProviderCanonicalized} />,
    );
    expect(html).toContain("tone-cyan");
    expect(html).toContain("MODEL_ORDER_CANONICALIZED");
  });

  it("places Guardian Council as the active strategy view on Overview", () => {
    const html = renderToStaticMarkup(<OverviewPage state={withCouncil(fixtureProviderCanonicalized)} />);
    expect(html).toContain('data-card="guardian-council"');
    expect(html).toContain("Why this directive");
    expect(html).toContain("Authority stack");
    expect(html).toContain("Guardian Council");
    expect(html).toContain("Five-Day Directive");
    expect(html).toContain("ActionExecutor");
  });

  it("normalizes sparse API bodies without inventing prose", () => {
    const view = normalizeCouncilView({
      present: true,
      strategy_system: "GUARDIAN_COUNCIL",
      install_source: "PROVIDER",
      guardians: [{ rank: 1, guardian_id: "HOSTILE_DEFENSE", label: "Hostile", severity: "LOW" }],
    });
    const why = buildWhyDirective(view);
    expect(why.find((r) => r.key === "top_risk")?.value).toBe(NOT_AVAILABLE);
    expect(why.find((r) => r.key === "material_conflict")?.value).toBe(NOT_AVAILABLE);
  });

  it("exports the E-lane fixture set", () => {
    expect(Object.keys(COUNCIL_UI_FIXTURES).sort()).toEqual(
      [
        "baseline",
        "emergency_amendment",
        "historical",
        "legacy_while_council_active",
        "provider_accepted",
        "provider_canonicalized",
        "unknown_coverage",
      ].sort(),
    );
  });
});
