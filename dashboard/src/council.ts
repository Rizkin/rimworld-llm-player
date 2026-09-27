/**
 * Guardian Council UI helpers — persisted fields only, zero LLM prose.
 * Binds to GET /api/dashboard/council (and DashState.council when embedded).
 */

export const NOT_AVAILABLE = "NOT AVAILABLE";
export const HISTORICAL_LABEL = "HISTORICAL";

export type ModelOrderStatus =
  | "MODEL_ORDER_ACCEPTED"
  | "MODEL_ORDER_CANONICALIZED"
  | "MODEL_ORDER_INVALID"
  | string;

export interface OrderCorrectionRow {
  objective_id: string;
  model_requested_index: number;
  effective_compiled_index: number;
  reason: string;
}

export interface GuardianCardRow {
  rank: number;
  guardian_id: string;
  label: string;
  severity: string | null;
  top_risk?: string | null;
  top_candidate?: string | null;
  candidate_count?: number;
  risks?: string[];
  objectives?: string[];
  evidence?: string[];
  constraints?: string[];
  suggestions?: string[];
  assessment?: string | null;
  candidates?: Array<Record<string, unknown>>;
}

export interface CouncilCycleOption {
  cycle_id: string;
  snapshot_id?: string | null;
  directive_id?: string | null;
  is_current?: boolean;
  label?: string | null;
}

export interface CouncilView {
  present: boolean;
  strategy_system: string;
  model: string | null;
  status_label: string | null;
  run_id: string | null;
  cycle_id: string | null;
  snapshot_id: string | null;
  directive_id: string | null;
  install_source: string | null;
  install_label: string | null;
  is_qwen_success: boolean;
  strategic_intent: string | null;
  guardians: GuardianCardRow[];
  guardian_count: number;
  arbiter_conflicts: Array<Record<string, unknown>>;
  arbiter?: Record<string, unknown> | null;
  needle_source: string | null;
  needle_source_id: string | null;
  grand_state: string;
  commander_state: string;
  legacy_label: string;
  cost: Record<string, unknown>;
  /** Persisted Why fields (flat). Missing → NOT AVAILABLE in UI. */
  top_risk: string | null;
  top_objective: string | null;
  material_conflict: string | null;
  model_order_status: ModelOrderStatus | null;
  model_requested_order: string[];
  effective_compiled_order: string[];
  corrections: OrderCorrectionRow[];
  council_schema_version: string | null;
  arbiter_policy_version: string | null;
  compiler_policy_version: string | null;
  historical: boolean;
  cycles: CouncilCycleOption[];
  amendment_id: string | null;
  failure_class: string | null;
  raw?: Record<string, unknown>;
}

export interface WhyDirectiveRow {
  key: string;
  label: string;
  value: string;
}

function isNotAvailableLiteral(value: unknown): boolean {
  return typeof value === "string" && value.trim().toUpperCase() === "NOT AVAILABLE";
}

export function fieldOrNa(value: unknown): string {
  if (value == null || isNotAvailableLiteral(value)) return NOT_AVAILABLE;
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed ? trimmed : NOT_AVAILABLE;
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return NOT_AVAILABLE;
}

export function listOrEmpty(value: unknown): string[] {
  if (!Array.isArray(value) || isNotAvailableLiteral(value)) return [];
  return value.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
}

function asCorrections(value: unknown): OrderCorrectionRow[] {
  if (!Array.isArray(value)) return [];
  const out: OrderCorrectionRow[] = [];
  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const row = item as Record<string, unknown>;
    const objective_id = typeof row.objective_id === "string" ? row.objective_id : null;
    if (!objective_id) continue;
    out.push({
      objective_id,
      model_requested_index: typeof row.model_requested_index === "number" ? row.model_requested_index : 0,
      effective_compiled_index:
        typeof row.effective_compiled_index === "number" ? row.effective_compiled_index : 0,
      reason: typeof row.reason === "string" ? row.reason : NOT_AVAILABLE,
    });
  }
  return out;
}

function asGuardians(value: unknown): GuardianCardRow[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item): item is Record<string, unknown> => !!item && typeof item === "object")
    .map((row, index) => {
      const risks = listOrEmpty(row.risks);
      const objectives = listOrEmpty(row.objectives);
      const evidence = listOrEmpty(row.evidence);
      const constraints = listOrEmpty(row.constraints);
      const suggestions = listOrEmpty(row.suggestions).length
        ? listOrEmpty(row.suggestions)
        : objectives;
      return {
        rank: typeof row.rank === "number" ? row.rank : index + 1,
        guardian_id: String(row.guardian_id ?? `guardian-${index}`),
        label: String(row.label || row.guardian_id || `Guardian ${index + 1}`),
        severity: row.severity == null ? null : String(row.severity),
        top_risk: row.top_risk == null ? risks[0] ?? null : String(row.top_risk),
        top_candidate: row.top_candidate == null ? null : String(row.top_candidate),
        candidate_count: typeof row.candidate_count === "number" ? row.candidate_count : undefined,
        risks,
        objectives,
        evidence,
        constraints,
        suggestions,
        assessment: row.assessment == null ? null : String(row.assessment),
        candidates: Array.isArray(row.candidates)
          ? (row.candidates as Array<Record<string, unknown>>)
          : undefined,
      };
    });
}

function firstConflict(conflicts: Array<Record<string, unknown>>, arbiter: Record<string, unknown> | null): string | null {
  for (const item of conflicts) {
    if (typeof item.summary === "string" && item.summary.trim()) return item.summary;
    if (typeof item.kind === "string" && item.kind === "deferred" && typeof item.summary === "string") {
      return item.summary;
    }
    if (typeof item.key === "string") {
      const winner = item.winner != null ? String(item.winner) : null;
      return winner ? `${item.key} → ${winner}` : item.key;
    }
  }
  if (arbiter) {
    const deferred = arbiter.deferred_conflicts;
    if (Array.isArray(deferred) && deferred.length > 0) {
      const first = deferred[0];
      if (typeof first === "string") return first;
      if (first && typeof first === "object" && typeof (first as { summary?: unknown }).summary === "string") {
        return String((first as { summary: string }).summary);
      }
    }
    const conflictsAlt = arbiter.conflicts;
    if (Array.isArray(conflictsAlt) && typeof conflictsAlt[0] === "string") return conflictsAlt[0];
  }
  return null;
}

function topObjectiveFrom(body: Record<string, unknown>, order: string[]): string | null {
  if (typeof body.top_objective === "string" && body.top_objective.trim()) return body.top_objective;
  if (typeof body.top_candidate === "string" && body.top_candidate.trim()) return body.top_candidate;
  if (order.length > 0) return order[0];
  const directive = body.directive;
  if (directive && typeof directive === "object") {
    const d = directive as Record<string, unknown>;
    const po = d.priority_order ?? d.objectives;
    if (Array.isArray(po) && typeof po[0] === "string") return po[0];
    if (Array.isArray(po) && po[0] && typeof po[0] === "object") {
      const id = (po[0] as { objective_id?: unknown }).objective_id;
      if (typeof id === "string") return id;
    }
  }
  return null;
}

function needleStatus(source: string | null, sourceId: string | null, linked?: string | null): string {
  if (linked && !isNotAvailableLiteral(linked)) return linked;
  if (!source && !sourceId) return NOT_AVAILABLE;
  if (sourceId) return `linked:${sourceId}`;
  if (source && sourceId) return `${source} / ${sourceId}`;
  return source || NOT_AVAILABLE;
}

/** Deterministic Why rows — labels + persisted values only. Never invents sentences. */
export function buildWhyDirective(view: CouncilView): WhyDirectiveRow[] {
  const why =
    view.raw?.why_this_directive && typeof view.raw.why_this_directive === "object"
      ? (view.raw.why_this_directive as Record<string, unknown>)
      : null;

  const topRisk = why ? why.highest_priority_risk : view.top_risk;
  const topObjective = why ? why.top_selected_objective : view.top_objective;
  const material = why ? why.material_conflict : view.material_conflict;
  const install = why ? why.install_source : view.install_source;
  const orderStatusRaw = why?.model_order_status ?? view.model_order_status;
  const orderStatus =
    typeof orderStatusRaw === "string" && !isNotAvailableLiteral(orderStatusRaw) ? orderStatusRaw : null;

  let canonicalized = NOT_AVAILABLE;
  if (why && typeof why.order_canonicalized === "boolean") {
    canonicalized = why.order_canonicalized ? "YES" : "NO";
  } else if (orderStatus === "MODEL_ORDER_CANONICALIZED") canonicalized = "YES";
  else if (orderStatus === "MODEL_ORDER_ACCEPTED") canonicalized = "NO";
  else if (orderStatus === "MODEL_ORDER_INVALID") canonicalized = "INVALID (baseline path)";
  else if (orderStatus) canonicalized = orderStatus;

  const linkedNeedle =
    why && typeof why.needle_status === "string" ? why.needle_status : null;

  return [
    { key: "top_risk", label: "Top risk", value: fieldOrNa(topRisk) },
    { key: "top_objective", label: "Top objective", value: fieldOrNa(topObjective) },
    { key: "material_conflict", label: "Material conflict", value: fieldOrNa(material) },
    {
      key: "order_canonicalized",
      label: "Order canonicalized?",
      value: orderStatus ? `${canonicalized} (${orderStatus})` : NOT_AVAILABLE,
    },
    { key: "install_source", label: "Install source", value: fieldOrNa(install) },
    {
      key: "needle_status",
      label: "Needle status",
      value: needleStatus(view.needle_source, view.needle_source_id, linkedNeedle),
    },
  ];
}

export function orderStatusTone(status: ModelOrderStatus | null): "teal" | "amber" | "red" | "blue" | "cyan" {
  if (status === "MODEL_ORDER_CANONICALIZED") return "cyan";
  if (status === "MODEL_ORDER_ACCEPTED") return "teal";
  if (status === "MODEL_ORDER_INVALID") return "amber";
  return "blue";
}

export function installTone(source: string | null, isQwenSuccess: boolean): "teal" | "amber" | "violet" | "blue" {
  if (isQwenSuccess || source === "PROVIDER") return "teal";
  if (source === "BASELINE_SURVIVAL" || source === "EXTEND_PREVIOUS") return "amber";
  if (source?.startsWith("EMERGENCY")) return "violet";
  return "blue";
}

export function orderStatusCaption(status: ModelOrderStatus | null): string {
  if (status === "MODEL_ORDER_CANONICALIZED") {
    return "Canonicalized — legal objectives; Python reordered. Success, not a provider fallback.";
  }
  if (status === "MODEL_ORDER_ACCEPTED") {
    return "Accepted — Qwen order already matched Arbiter partial order.";
  }
  if (status === "MODEL_ORDER_INVALID") {
    return "Invalid — baseline install path. Not a Qwen success.";
  }
  return NOT_AVAILABLE;
}

export function emptyCouncilView(): CouncilView {
  return {
    present: false,
    strategy_system: "INACTIVE",
    model: null,
    status_label: null,
    run_id: null,
    cycle_id: null,
    snapshot_id: null,
    directive_id: null,
    install_source: null,
    install_label: null,
    is_qwen_success: false,
    strategic_intent: null,
    guardians: [],
    guardian_count: 0,
    arbiter_conflicts: [],
    arbiter: null,
    needle_source: null,
    needle_source_id: null,
    grand_state: "LEGACY",
    commander_state: "LEGACY",
    legacy_label: "LEGACY / HISTORICAL",
    cost: {},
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
    historical: false,
    cycles: [],
    amendment_id: null,
    failure_class: null,
  };
}

function strOrNull(value: unknown): string | null {
  if (typeof value !== "string" || isNotAvailableLiteral(value)) return null;
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

/** Normalize API or embedded DashState.council into CouncilView. */
export function normalizeCouncilView(body: Partial<CouncilView> | Record<string, unknown> | null | undefined): CouncilView {
  const base = emptyCouncilView();
  if (!body || typeof body !== "object") return base;
  const raw = body as Record<string, unknown>;
  const truth =
    raw.install_source_truth && typeof raw.install_source_truth === "object"
      ? (raw.install_source_truth as Record<string, unknown>)
      : null;
  const needle =
    raw.needle && typeof raw.needle === "object" ? (raw.needle as Record<string, unknown>) : null;
  const why =
    raw.why_this_directive && typeof raw.why_this_directive === "object"
      ? (raw.why_this_directive as Record<string, unknown>)
      : null;
  const orderCmp =
    raw.order_comparison && typeof raw.order_comparison === "object"
      ? (raw.order_comparison as Record<string, unknown>)
      : null;

  const requested = listOrEmpty(
    orderCmp?.model_requested_order ?? raw.model_requested_order,
  );
  const compiled = listOrEmpty(
    orderCmp?.effective_compiled_order ?? raw.effective_compiled_order,
  );
  const corrections = asCorrections(orderCmp?.corrections ?? raw.corrections);
  const conflicts = Array.isArray(raw.arbiter_conflicts)
    ? (raw.arbiter_conflicts.filter((item) => item && typeof item === "object") as Array<Record<string, unknown>>)
    : [];
  const arbiter =
    raw.arbiter && typeof raw.arbiter === "object" ? (raw.arbiter as Record<string, unknown>) : null;
  const guardians = asGuardians(raw.guardians);

  const topRisk =
    strOrNull(why?.highest_priority_risk) ??
    strOrNull(raw.top_risk) ??
    guardians.find((g) => g.top_risk)?.top_risk ??
    null;

  let material: string | null = strOrNull(why?.material_conflict) ?? strOrNull(raw.material_conflict);
  if (!material && why?.material_conflict && typeof why.material_conflict === "object") {
    const mc = why.material_conflict as { summary?: unknown; key?: unknown };
    material = strOrNull(mc.summary) ?? strOrNull(mc.key);
  }
  if (!material) material = firstConflict(conflicts, arbiter);

  const installSource =
    strOrNull(why?.install_source) ??
    strOrNull(raw.install_source) ??
    (truth ? strOrNull(truth.install_source) : null);

  const isQwen =
    typeof raw.is_qwen_success === "boolean"
      ? raw.is_qwen_success
      : truth
        ? Boolean(truth.is_qwen_success)
        : installSource === "PROVIDER";

  const cycles = Array.isArray(raw.cycles)
    ? (raw.cycles.filter((c) => c && typeof c === "object") as CouncilCycleOption[])
    : [];

  const historical =
    typeof raw.historical === "boolean"
      ? raw.historical
      : typeof raw.view_label === "string"
        ? raw.view_label.toUpperCase() === "HISTORICAL"
        : typeof raw.view_mode === "string"
          ? raw.view_mode.toUpperCase() === "HISTORICAL"
          : false;

  const modelOrderStatus =
    strOrNull(orderCmp?.model_order_status) ?? strOrNull(raw.model_order_status);

  const topFromWhy = strOrNull(why?.top_selected_objective);
  const schemaOrNull = (v: unknown) => strOrNull(v);

  return {
    ...base,
    present: Boolean(
      raw.present ??
        raw.directive_id ??
        raw.enabled_setting ??
        raw.strategy_system === "GUARDIAN_COUNCIL",
    ),
    strategy_system: typeof raw.strategy_system === "string" ? raw.strategy_system : base.strategy_system,
    model: typeof raw.model === "string" ? raw.model : null,
    status_label: typeof raw.status_label === "string" ? raw.status_label : null,
    run_id: typeof raw.run_id === "string" ? raw.run_id : null,
    cycle_id: typeof raw.cycle_id === "string" ? raw.cycle_id : null,
    snapshot_id: typeof raw.snapshot_id === "string" ? raw.snapshot_id : null,
    directive_id: typeof raw.directive_id === "string" ? raw.directive_id : null,
    install_source: installSource,
    install_label:
      typeof raw.install_label === "string"
        ? raw.install_label
        : truth && typeof truth.label === "string"
          ? truth.label
          : null,
    is_qwen_success: isQwen,
    strategic_intent: typeof raw.strategic_intent === "string" ? raw.strategic_intent : null,
    guardians,
    guardian_count: typeof raw.guardian_count === "number" ? raw.guardian_count : guardians.length,
    arbiter_conflicts: conflicts,
    arbiter,
    needle_source:
      typeof raw.needle_source === "string"
        ? raw.needle_source
        : needle && typeof needle.strategy_source === "string"
          ? needle.strategy_source
          : null,
    needle_source_id:
      typeof raw.needle_source_id === "string"
        ? raw.needle_source_id
        : needle && typeof needle.strategy_source_id === "string"
          ? needle.strategy_source_id
          : null,
    grand_state: typeof raw.grand_state === "string" ? raw.grand_state : base.grand_state,
    commander_state: typeof raw.commander_state === "string" ? raw.commander_state : base.commander_state,
    legacy_label: typeof raw.legacy_label === "string" ? raw.legacy_label : base.legacy_label,
    cost: raw.cost && typeof raw.cost === "object" ? (raw.cost as Record<string, unknown>) : {},
    top_risk: topRisk,
    top_objective:
      topFromWhy ?? topObjectiveFrom(raw, compiled.length ? compiled : requested),
    material_conflict: material,
    model_order_status: modelOrderStatus,
    model_requested_order: requested,
    effective_compiled_order: compiled,
    corrections,
    council_schema_version: schemaOrNull(raw.council_schema_version),
    arbiter_policy_version: schemaOrNull(raw.arbiter_policy_version),
    compiler_policy_version: schemaOrNull(raw.compiler_policy_version),
    historical,
    cycles,
    amendment_id: typeof raw.amendment_id === "string" ? raw.amendment_id : null,
    failure_class: typeof raw.failure_class === "string" ? raw.failure_class : null,
    raw,
  };
}

export function councilFetchPath(runId: string | null, cycleId: string | null): string {
  const params = new URLSearchParams();
  if (runId) params.set("run_id", runId);
  if (cycleId) params.set("cycle_id", cycleId);
  const q = params.toString();
  return q ? `/api/dashboard/council?${q}` : "/api/dashboard/council";
}
