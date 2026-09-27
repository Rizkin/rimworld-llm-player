/**
 * Colony Stress — browser-only pure derivation over live/council fields.
 * Never invents series; UNKNOWN domains are excluded from the weighted score.
 */

import type { CouncilView } from "./council";
import type { DashState, Metric } from "./types";

export type StressBand = "STABLE" | "WATCH" | "ELEVATED" | "CRITICAL" | "INSUFFICIENT_DATA";
export type DomainTrust = "OK" | "UNKNOWN";

export interface StressDomain {
  id: string;
  label: string;
  weight: number;
  trust: DomainTrust;
  /** 0–100 pressure contribution when trust is OK; null when UNKNOWN. */
  pressure: number | null;
  note: string;
}

export interface ColonyStress {
  score: number | null;
  band: StressBand;
  coverage_pct: number;
  insufficient: boolean;
  domains: StressDomain[];
  top_contributors: Array<{ id: string; label: string; pressure: number; weight: number }>;
}

export const STRESS_WEIGHTS = {
  food: 20,
  medical: 15,
  hostile: 20,
  mood: 10,
  infrastructure: 10,
  workforce: 10,
  strategy: 10,
  prosperity: 5,
} as const;

const GUARDIAN_ICON_BY_ID: Record<string, string> = {
  HOSTILE_DEFENSE: "/assets/hud/guardians/guardian-hostile.svg",
  MEDICAL_HEALTH: "/assets/hud/guardians/guardian-medical.svg",
  FOOD_AGRICULTURE: "/assets/hud/guardians/guardian-food.svg",
  ENVIRONMENT_SHELTER: "/assets/hud/guardians/guardian-environment.svg",
  POPULATION_WORKFORCE: "/assets/hud/guardians/guardian-population.svg",
  POWER_INFRASTRUCTURE: "/assets/hud/guardians/guardian-power.svg",
  RESOURCES_LOGISTICS: "/assets/hud/guardians/guardian-resources.svg",
  TECHNOLOGY_RESEARCH: "/assets/hud/guardians/guardian-technology.svg",
  WORLD_DIPLOMACY: "/assets/hud/guardians/guardian-diplomacy.svg",
  PROSPERITY_DEVELOPMENT: "/assets/hud/guardians/guardian-prosperity.svg",
};

export function guardianIconSrc(guardianId: string): string {
  return GUARDIAN_ICON_BY_ID[guardianId] ?? "/assets/hud/status/status-alert.svg";
}

function clamp01(n: number): number {
  if (Number.isNaN(n)) return 0;
  return Math.max(0, Math.min(100, n));
}

function latestSample(samples: Metric[]): Metric | null {
  if (!samples.length) return null;
  return samples[samples.length - 1] ?? null;
}

function foodPressure(foodDays: number | null): StressDomain {
  if (foodDays == null || Number.isNaN(foodDays)) {
    return {
      id: "food",
      label: "Food",
      weight: STRESS_WEIGHTS.food,
      trust: "UNKNOWN",
      pressure: null,
      note: "food_days not recorded",
    };
  }
  // ≥10d ≈ calm; 0d ≈ max pressure.
  const pressure = clamp01(100 - foodDays * 10);
  return {
    id: "food",
    label: "Food",
    weight: STRESS_WEIGHTS.food,
    trust: "OK",
    pressure,
    note: `${foodDays.toFixed(1)} food days`,
  };
}

function medicalPressure(state: DashState, sample: Metric | null): StressDomain {
  const medicine = state.game.medicine ?? sample?.medicine ?? null;
  const downed = sample?.population_downed ?? null;
  const pop = state.game.population ?? sample?.population ?? null;
  if (medicine == null && downed == null) {
    return {
      id: "medical",
      label: "Medical",
      weight: STRESS_WEIGHTS.medical,
      trust: "UNKNOWN",
      pressure: null,
      note: "medicine / downed not recorded",
    };
  }
  let pressure = 0;
  const notes: string[] = [];
  if (medicine != null) {
    pressure = Math.max(pressure, clamp01(100 - medicine * 8));
    notes.push(`medicine ${medicine}`);
  }
  if (downed != null && pop != null && pop > 0) {
    pressure = Math.max(pressure, clamp01((downed / pop) * 100));
    notes.push(`downed ${downed}/${pop}`);
  } else if (downed != null && downed > 0) {
    pressure = Math.max(pressure, clamp01(40 + downed * 15));
    notes.push(`downed ${downed}`);
  }
  return {
    id: "medical",
    label: "Medical",
    weight: STRESS_WEIGHTS.medical,
    trust: "OK",
    pressure,
    note: notes.join(" · ") || "medical ok",
  };
}

function hostilePressure(state: DashState, sample: Metric | null): StressDomain {
  const hostiles = state.game.hostile_count ?? sample?.hostile_count ?? null;
  const phase = state.game.combat_phase ?? sample?.combat_phase ?? null;
  const under = sample?.under_attack ?? null;
  if (hostiles == null && phase == null && under == null) {
    return {
      id: "hostile",
      label: "Hostile",
      weight: STRESS_WEIGHTS.hostile,
      trust: "UNKNOWN",
      pressure: null,
      note: "hostile fields not recorded",
    };
  }
  let pressure = 0;
  const notes: string[] = [];
  if (hostiles != null) {
    pressure = Math.max(pressure, clamp01(hostiles * 25));
    notes.push(`hostiles ${hostiles}`);
  }
  if (under != null && under > 0) {
    pressure = Math.max(pressure, 85);
    notes.push("under attack");
  }
  if (phase && !["NONE", "IDLE", "NO_THREAT", "PEACE"].includes(phase.toUpperCase())) {
    pressure = Math.max(pressure, 70);
    notes.push(`phase ${phase}`);
  }
  return {
    id: "hostile",
    label: "Hostile",
    weight: STRESS_WEIGHTS.hostile,
    trust: "OK",
    pressure,
    note: notes.join(" · ") || "no hostiles",
  };
}

function moodPressure(state: DashState): StressDomain {
  const moods = state.colonists.map((c) => c.mood).filter((m): m is number => m != null && !Number.isNaN(m));
  if (moods.length === 0) {
    return {
      id: "mood",
      label: "Mood",
      weight: STRESS_WEIGHTS.mood,
      trust: "UNKNOWN",
      pressure: null,
      note: "colonist mood not recorded",
    };
  }
  const avg = moods.reduce((a, b) => a + b, 0) / moods.length;
  // RimWorld mood often 0–1 or 0–100; normalize.
  const norm = avg <= 1.5 ? avg * 100 : avg;
  const pressure = clamp01(100 - norm);
  return {
    id: "mood",
    label: "Mood",
    weight: STRESS_WEIGHTS.mood,
    trust: "OK",
    pressure,
    note: `avg mood ${norm.toFixed(0)}`,
  };
}

function infrastructurePressure(sample: Metric | null): StressDomain {
  if (!sample) {
    return {
      id: "infrastructure",
      label: "Infrastructure",
      weight: STRESS_WEIGHTS.infrastructure,
      trust: "UNKNOWN",
      pressure: null,
      note: "no metric sample",
    };
  }
  const margin = sample.power_margin ?? null;
  const unpowered = sample.critical_unpowered ?? null;
  const grid = sample.power_grid_status ?? null;
  if (margin == null && unpowered == null && (grid == null || grid === "NOT_RECORDED")) {
    return {
      id: "infrastructure",
      label: "Infrastructure",
      weight: STRESS_WEIGHTS.infrastructure,
      trust: "UNKNOWN",
      pressure: null,
      note: "power fields not recorded",
    };
  }
  let pressure = 0;
  const notes: string[] = [];
  if (margin != null) {
    // Negative margin → high stress; large positive → calm.
    pressure = Math.max(pressure, clamp01(50 - margin * 5));
    notes.push(`power margin ${margin}`);
  }
  if (unpowered != null && unpowered > 0) {
    pressure = Math.max(pressure, clamp01(60 + unpowered * 10));
    notes.push(`unpowered ${unpowered}`);
  }
  if (grid === "NO_GRID") {
    pressure = Math.max(pressure, 55);
    notes.push("no grid");
  }
  return {
    id: "infrastructure",
    label: "Infrastructure",
    weight: STRESS_WEIGHTS.infrastructure,
    trust: "OK",
    pressure,
    note: notes.join(" · ") || "power ok",
  };
}

function workforcePressure(state: DashState, sample: Metric | null): StressDomain {
  const pop = state.game.population ?? sample?.population ?? null;
  if (pop == null) {
    return {
      id: "workforce",
      label: "Workforce",
      weight: STRESS_WEIGHTS.workforce,
      trust: "UNKNOWN",
      pressure: null,
      note: "population not recorded",
    };
  }
  const downed = sample?.population_downed ?? state.colonists.filter((c) => c.downed).length;
  const beds = state.game.bed_capacity;
  let pressure = pop <= 0 ? 90 : clamp01(Math.max(0, 3 - pop) * 25);
  const notes = [`pop ${pop}`];
  if (typeof downed === "number" && downed > 0 && pop > 0) {
    pressure = Math.max(pressure, clamp01((downed / pop) * 100));
    notes.push(`downed ${downed}`);
  }
  if (beds != null && beds > 0 && pop > beds) {
    pressure = Math.max(pressure, clamp01(((pop - beds) / beds) * 80));
    notes.push(`beds ${beds}`);
  }
  return {
    id: "workforce",
    label: "Workforce",
    weight: STRESS_WEIGHTS.workforce,
    trust: "OK",
    pressure,
    note: notes.join(" · "),
  };
}

function strategyPressure(
  state: DashState,
  council: CouncilView | null | undefined,
): StressDomain {
  const hasCouncil = Boolean(council?.present || state.council?.present);
  const install = council?.install_source ?? (state.council?.install_source as string | null | undefined) ?? null;
  const order = council?.model_order_status ?? null;
  const concerns = state.concerns.length;
  if (!hasCouncil && !state.planner.result && concerns === 0 && !state.strategy.title) {
    return {
      id: "strategy",
      label: "Strategy execution",
      weight: STRESS_WEIGHTS.strategy,
      trust: "UNKNOWN",
      pressure: null,
      note: "strategy fields not recorded",
    };
  }
  let pressure = 0;
  const notes: string[] = [];
  if (install === "BASELINE_SURVIVAL") {
    pressure = Math.max(pressure, 55);
    notes.push("baseline fallback");
  }
  if (order === "MODEL_ORDER_INVALID") {
    pressure = Math.max(pressure, 70);
    notes.push("order invalid");
  } else if (order === "MODEL_ORDER_CANONICALIZED") {
    pressure = Math.max(pressure, 15);
    notes.push("order canonicalized");
  } else if (order === "MODEL_ORDER_ACCEPTED") {
    notes.push("order accepted");
  }
  if (concerns > 0) {
    pressure = Math.max(pressure, clamp01(20 + concerns * 12));
    notes.push(`concerns ${concerns}`);
  }
  const critAlerts = state.alerts.filter((a) => {
    if (!a.active) return false;
    const blob = `${a.severity ?? ""} ${a.priority ?? ""}`.toUpperCase();
    return blob.includes("CRIT");
  }).length;
  if (critAlerts > 0) {
    pressure = Math.max(pressure, clamp01(50 + critAlerts * 15));
    notes.push(`crit alerts ${critAlerts}`);
  }
  return {
    id: "strategy",
    label: "Strategy execution",
    weight: STRESS_WEIGHTS.strategy,
    trust: "OK",
    pressure,
    note: notes.join(" · ") || "strategy nominal",
  };
}

function prosperityPressure(sample: Metric | null, state: DashState): StressDomain {
  const wealth = sample?.wealth ?? null;
  const high = state.alert_panel?.warning_count ?? sample?.active_high_alerts ?? null;
  if (wealth == null && high == null) {
    return {
      id: "prosperity",
      label: "Prosperity",
      weight: STRESS_WEIGHTS.prosperity,
      trust: "UNKNOWN",
      pressure: null,
      note: "wealth / alerts not recorded",
    };
  }
  let pressure = 0;
  const notes: string[] = [];
  if (wealth != null) {
    // Soft curve: very low wealth → pressure; high wealth → calm.
    pressure = Math.max(pressure, clamp01(100 - Math.log10(Math.max(wealth, 1)) * 25));
    notes.push(`wealth ${wealth}`);
  }
  if (high != null && high > 0) {
    pressure = Math.max(pressure, clamp01(30 + high * 10));
    notes.push(`high alerts ${high}`);
  }
  return {
    id: "prosperity",
    label: "Prosperity",
    weight: STRESS_WEIGHTS.prosperity,
    trust: "OK",
    pressure,
    note: notes.join(" · ") || "prosperity ok",
  };
}

export function stressBandFor(score: number): Exclude<StressBand, "INSUFFICIENT_DATA"> {
  if (score <= 25) return "STABLE";
  if (score <= 50) return "WATCH";
  if (score <= 75) return "ELEVATED";
  return "CRITICAL";
}

export function deriveColonyStress(
  state: DashState,
  council?: CouncilView | null,
): ColonyStress {
  const sample = latestSample(state.metrics.samples);
  const domains: StressDomain[] = [
    foodPressure(state.game.food_days),
    medicalPressure(state, sample),
    hostilePressure(state, sample),
    moodPressure(state),
    infrastructurePressure(sample),
    workforcePressure(state, sample),
    strategyPressure(state, council),
    prosperityPressure(sample, state),
  ];

  const known = domains.filter((d) => d.trust === "OK" && d.pressure != null);
  const coverageWeight = known.reduce((sum, d) => sum + d.weight, 0);
  const coverage_pct = Math.round(coverageWeight);

  if (coverage_pct < 60) {
    return {
      score: null,
      band: "INSUFFICIENT_DATA",
      coverage_pct,
      insufficient: true,
      domains,
      top_contributors: [],
    };
  }

  let weighted = 0;
  for (const d of known) {
    weighted += (d.pressure as number) * d.weight;
  }
  const score = Math.round(weighted / coverageWeight);
  const top_contributors = [...known]
    .sort((a, b) => (b.pressure as number) * b.weight - (a.pressure as number) * a.weight)
    .slice(0, 3)
    .map((d) => ({
      id: d.id,
      label: d.label,
      pressure: d.pressure as number,
      weight: d.weight,
    }));

  return {
    score,
    band: stressBandFor(score),
    coverage_pct,
    insufficient: false,
    domains,
    top_contributors,
  };
}

/** Map guardian severity → 0–100 bar for display (not a new score). */
export function guardianPressureFromSeverity(severity: string | null | undefined): number | null {
  if (severity == null || !String(severity).trim()) return null;
  const s = String(severity).toUpperCase();
  if (s.includes("CRIT")) return 95;
  if (s.includes("HIGH") || s.includes("DANGER")) return 75;
  if (s.includes("MED") || s.includes("WARN") || s.includes("ELEV")) return 55;
  if (s.includes("LOW") || s.includes("WATCH") || s.includes("INFO")) return 25;
  return 40;
}
