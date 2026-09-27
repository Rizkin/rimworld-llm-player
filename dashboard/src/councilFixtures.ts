/**
 * Offline fixtures for Guardian Council UI (Track C+D).
 * Integrator / lane E can reuse these shapes for API + Vitest.
 */
import type { CouncilView } from "./council";
import { GUARDIAN_FIXTURE_IDS } from "./councilFixturesMeta";

function tenGuardians(overrides?: Partial<CouncilView["guardians"][number]>[]): CouncilView["guardians"] {
  return GUARDIAN_FIXTURE_IDS.map((id, index) => ({
    rank: index + 1,
    guardian_id: id,
    label: id.replaceAll("_", " "),
    severity: index === 0 ? "CRITICAL" : index === 2 ? "HIGH" : "LOW",
    top_risk: `risk-${id}`,
    top_candidate: index === 2 ? "food.meals.secure" : `obj.${index}`,
    candidate_count: 1,
    risks: [`risk-${id}`],
    objectives: [`obj.${index}`],
    evidence: [`evidence-${id}`],
    constraints: index < 3 ? [`constraint-${id}`] : [],
    suggestions: [`suggest-${id}`],
    assessment: `Assessment for ${id}`,
    ...(overrides?.[index] ?? {}),
  }));
}

const baseMeta = {
  present: true,
  strategy_system: "GUARDIAN_COUNCIL",
  model: "qwen/qwen3.7-flash",
  status_label: "ACTIVE",
  run_id: "run-council-ui",
  cycle_id: "c0",
  snapshot_id: "council-run-council-ui-c0",
  directive_id: "council-dir-001",
  install_label: "Qwen-generated Council synthesis compiled into directive",
  is_qwen_success: true,
  strategic_intent: "Secure meals then medicine",
  guardians: tenGuardians(),
  guardian_count: 10,
  arbiter_conflicts: [{ kind: "deferred", summary: "steel contested" }],
  arbiter: { deferred_conflicts: ["steel contested"], priority_tiers: {} },
  needle_source: "GUARDIAN_COUNCIL",
  needle_source_id: "council-dir-001",
  grand_state: "DISABLED",
  commander_state: "DISABLED",
  legacy_label: "LEGACY / HISTORICAL",
  cost: { input_tokens: 100, output_tokens: 40 },
  top_risk: "food buffer thin",
  top_objective: "food.meals.secure",
  material_conflict: "steel contested",
  council_schema_version: "council_v1",
  arbiter_policy_version: "arbiter_v1",
  compiler_policy_version: "tier_order_topo_v1",
  historical: false,
  cycles: [
    { cycle_id: "c0", snapshot_id: "council-run-council-ui-c0", directive_id: "council-dir-001", is_current: true },
    { cycle_id: "c-prev", snapshot_id: "council-run-council-ui-c-prev", directive_id: "council-dir-000", is_current: false },
  ],
  amendment_id: null,
  failure_class: null,
  corrections: [] as CouncilView["corrections"],
  model_requested_order: [] as string[],
  effective_compiled_order: [] as string[],
  model_order_status: null as CouncilView["model_order_status"],
  install_source: "PROVIDER" as string | null,
};

export const fixtureProviderAccepted: CouncilView = {
  ...baseMeta,
  install_source: "PROVIDER",
  is_qwen_success: true,
  model_order_status: "MODEL_ORDER_ACCEPTED",
  model_requested_order: ["food.meals.secure", "med.reserve.hold"],
  effective_compiled_order: ["food.meals.secure", "med.reserve.hold"],
  corrections: [],
};

export const fixtureProviderCanonicalized: CouncilView = {
  ...baseMeta,
  install_source: "PROVIDER",
  is_qwen_success: true,
  status_label: "ACTIVE",
  model_order_status: "MODEL_ORDER_CANONICALIZED",
  model_requested_order: ["med.reserve.hold", "food.meals.secure"],
  effective_compiled_order: ["food.meals.secure", "med.reserve.hold"],
  corrections: [
    {
      objective_id: "food.meals.secure",
      model_requested_index: 2,
      effective_compiled_index: 1,
      reason: "must_precede / tier",
    },
    {
      objective_id: "med.reserve.hold",
      model_requested_index: 1,
      effective_compiled_index: 2,
      reason: "must_precede / tier",
    },
  ],
};

export const fixtureBaseline: CouncilView = {
  ...baseMeta,
  status_label: "BASELINE",
  install_source: "BASELINE_SURVIVAL",
  install_label: "Deterministic survival fallback",
  is_qwen_success: false,
  failure_class: "MODEL_RESULT_INVALID",
  model_order_status: "MODEL_ORDER_INVALID",
  model_requested_order: [],
  effective_compiled_order: ["food.meals.secure"],
  corrections: [],
  directive_id: "baseline-1",
  needle_source_id: "baseline-1",
};

export const fixtureUnknownCoverage: CouncilView = {
  ...fixtureProviderAccepted,
  top_risk: null,
  top_objective: null,
  material_conflict: null,
  model_order_status: null,
  model_requested_order: [],
  effective_compiled_order: [],
  corrections: [],
  council_schema_version: null,
  arbiter_policy_version: null,
  compiler_policy_version: null,
  guardians: tenGuardians().map((g) => ({
    ...g,
    severity: null,
    top_risk: null,
    evidence: [],
    constraints: [],
    suggestions: [],
    assessment: null,
  })),
  arbiter_conflicts: [],
};

export const fixtureHistorical: CouncilView = {
  ...fixtureProviderAccepted,
  historical: true,
  cycle_id: "c-prev",
  snapshot_id: "council-run-council-ui-c-prev",
  directive_id: "council-dir-000",
  status_label: "HISTORICAL",
};

export const fixtureEmergencyAmendment: CouncilView = {
  ...fixtureProviderAccepted,
  amendment_id: "em-001",
  install_source: "EMERGENCY_AMENDMENT",
  is_qwen_success: false,
  install_label: "Emergency survival amendment",
  status_label: "AMENDED",
};

export const fixtureLegacyWhileCouncilActive: CouncilView = {
  ...fixtureProviderAccepted,
  grand_state: "DISABLED",
  commander_state: "DISABLED",
  legacy_label: "LEGACY / HISTORICAL",
};

export const COUNCIL_UI_FIXTURES = {
  provider_accepted: fixtureProviderAccepted,
  provider_canonicalized: fixtureProviderCanonicalized,
  baseline: fixtureBaseline,
  unknown_coverage: fixtureUnknownCoverage,
  historical: fixtureHistorical,
  emergency_amendment: fixtureEmergencyAmendment,
  legacy_while_council_active: fixtureLegacyWhileCouncilActive,
} as const;
