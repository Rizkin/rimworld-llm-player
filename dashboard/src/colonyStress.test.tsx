import { describe, expect, it } from "vitest";
import { deriveColonyStress, stressBandFor, guardianIconSrc } from "./colonyStress";
import { emptyState } from "./model";
import { fixtureProviderCanonicalized, fixtureBaseline, fixtureUnknownCoverage } from "./councilFixtures";
import type { DashState, Metric } from "./types";

function sample(partial: Partial<Metric>): Metric {
  return {
    game_tick: 1,
    population: null,
    food_days: null,
    outside_temperature: null,
    active_critical_alerts: null,
    active_high_alerts: null,
    combat_phase: null,
    ...partial,
  };
}

function richState(overrides?: Partial<DashState>): DashState {
  return {
    ...emptyState,
    game: {
      ...emptyState.game,
      food_days: 4,
      population: 5,
      medicine: 8,
      hostile_count: 0,
      bed_capacity: 6,
    },
    colonists: [
      {
        pawn_id: 1,
        name: "A",
        health: null,
        downed: false,
        bleeding: false,
        hunger: null,
        rest: null,
        mood: 0.65,
        current_job: null,
        drafted: false,
        weapon: null,
        traits: [],
        incapabilities: [],
        skills: [],
        stale: false,
        role: { primary_roles: [], secondary_roles: [], explanation: [], suitability: {} },
        ownership: null,
      },
    ],
    metrics: {
      samples: [
        sample({
          food_days: 4,
          population: 5,
          medicine: 8,
          hostile_count: 0,
          power_margin: 2,
          wealth: 12000,
          population_downed: 0,
        }),
      ],
    },
    council: {
      ...emptyState.council!,
      present: true,
      install_source: "PROVIDER",
    },
    ...overrides,
  };
}

describe("deriveColonyStress", () => {
  it("scores coverage and bands from live fields", () => {
    const stress = deriveColonyStress(richState(), fixtureProviderCanonicalized);
    expect(stress.insufficient).toBe(false);
    expect(stress.coverage_pct).toBeGreaterThanOrEqual(60);
    expect(stress.score).toBeTypeOf("number");
    expect(stress.score).toBeGreaterThanOrEqual(0);
    expect(stress.score).toBeLessThanOrEqual(100);
    expect(["STABLE", "WATCH", "ELEVATED", "CRITICAL"]).toContain(stress.band);
    expect(stress.top_contributors.length).toBeGreaterThan(0);
    expect(stress.top_contributors.length).toBeLessThanOrEqual(3);
  });

  it("maps bands", () => {
    expect(stressBandFor(0)).toBe("STABLE");
    expect(stressBandFor(25)).toBe("STABLE");
    expect(stressBandFor(26)).toBe("WATCH");
    expect(stressBandFor(50)).toBe("WATCH");
    expect(stressBandFor(51)).toBe("ELEVATED");
    expect(stressBandFor(75)).toBe("ELEVATED");
    expect(stressBandFor(76)).toBe("CRITICAL");
    expect(stressBandFor(100)).toBe("CRITICAL");
  });

  it("marks insufficient when coverage under 60", () => {
    const stress = deriveColonyStress(emptyState, fixtureUnknownCoverage);
    expect(stress.coverage_pct).toBeLessThan(60);
    expect(stress.band).toBe("INSUFFICIENT_DATA");
    expect(stress.score).toBeNull();
    expect(stress.insufficient).toBe(true);
  });

  it("excludes UNKNOWN domains instead of treating as zero", () => {
    const state = richState({
      colonists: [],
      metrics: { samples: [sample({ food_days: 2, population: 3, hostile_count: 1, medicine: 2 })] },
      game: { ...emptyState.game, food_days: 2, population: 3, hostile_count: 1, medicine: 2 },
    });
    const stress = deriveColonyStress(state, fixtureProviderCanonicalized);
    const mood = stress.domains.find((d) => d.id === "mood");
    expect(mood?.trust).toBe("UNKNOWN");
    expect(mood?.pressure).toBeNull();
    expect(stress.coverage_pct).toBeLessThan(100);
  });

  it("raises stress on baseline fallback strategy path", () => {
    const calm = deriveColonyStress(richState(), fixtureProviderCanonicalized);
    const baseline = deriveColonyStress(richState(), fixtureBaseline);
    const calmStrategy = calm.domains.find((d) => d.id === "strategy")?.pressure ?? 0;
    const baseStrategy = baseline.domains.find((d) => d.id === "strategy")?.pressure ?? 0;
    expect(baseStrategy).toBeGreaterThan(calmStrategy);
  });

  it("maps all ten guardian icon paths", () => {
    const ids = [
      "HOSTILE_DEFENSE",
      "MEDICAL_HEALTH",
      "FOOD_AGRICULTURE",
      "ENVIRONMENT_SHELTER",
      "POPULATION_WORKFORCE",
      "POWER_INFRASTRUCTURE",
      "RESOURCES_LOGISTICS",
      "TECHNOLOGY_RESEARCH",
      "WORLD_DIPLOMACY",
      "PROSPERITY_DEVELOPMENT",
    ];
    for (const id of ids) {
      expect(guardianIconSrc(id)).toMatch(/\/assets\/hud\/guardians\/guardian-/);
    }
  });
});
