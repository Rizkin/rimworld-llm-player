import { useMemo, useState } from "react";
import { severityWord } from "./model";
import type { ActionRow, AlertRow, Concern, DashState, TimelineRow } from "./types";

export type FeedFilter =
  | "ALL"
  | "CRITICAL"
  | "COUNCIL"
  | "OPENROUTER"
  | "NEEDLE"
  | "REFLEX"
  | "ACTIONS"
  | "SYSTEM";

export interface PhosphorRow {
  id: string;
  tick: number | null;
  category: string;
  title: string;
  summary: string;
  severity: string;
  source:
    | "timeline"
    | "dialog"
    | "action"
    | "concern"
    | "alert"
    | "watchdog"
    | "council"
    | "openrouter"
    | "needle"
    | "save"
    | "failure"
    | "validation"
    | "install"
    | "verification";
  /** Chronology stage within a cycle (lower = earlier). */
  stage?: number;
  groupKey?: string;
  count?: number;
}

const FILTERS: FeedFilter[] = [
  "ALL",
  "CRITICAL",
  "COUNCIL",
  "OPENROUTER",
  "NEEDLE",
  "REFLEX",
  "ACTIONS",
  "SYSTEM",
];

/** Preference: Council → OpenRouter → validation → install → Needle → Reflex → Action → Executor → verification. */
const STAGE = {
  council: 10,
  openrouter: 20,
  validation: 30,
  install: 40,
  needle: 50,
  reflex: 60,
  action: 70,
  executor: 80,
  verification: 90,
  other: 100,
} as const;

/** Never visually collapse these — keep each identity row. */
const NEVER_COLLAPSE =
  /\bP0\b|\bP1\b|MODEL_RESULT_INVALID|STRATEGY_INVALID|OPENROUTER_BUDGET_BLOCKED|\bBLOCKED\b|provider[_\s-]?fail|executor[_\s-]?fail|FAILED_VERIFIED|FAILED\b/i;

function rowSeverity(raw: string | null | undefined): string {
  return severityWord(raw);
}

function stageFor(row: PhosphorRow): number {
  if (row.stage != null) return row.stage;
  const blob = `${row.category} ${row.source} ${row.title}`.toLowerCase();
  if (row.source === "council" || /council|guardian|arbiter|directive/.test(blob)) return STAGE.council;
  if (row.source === "openrouter" || /openrouter|provider/.test(blob)) return STAGE.openrouter;
  if (row.source === "validation" || /validation|schema_valid|model_order/.test(blob)) return STAGE.validation;
  if (row.source === "install" || /install/.test(blob)) return STAGE.install;
  if (row.source === "needle" || /needle|planner/.test(blob)) return STAGE.needle;
  if (/reflex/.test(blob)) return STAGE.reflex;
  if (/verif/.test(blob)) return STAGE.verification;
  if (/executor|actionexecutor/.test(blob)) return STAGE.executor;
  if (row.source === "action" || row.category === "action") return STAGE.action;
  return STAGE.other;
}

function fromTimeline(item: TimelineRow): PhosphorRow {
  const actor = (item.actor || "").toLowerCase();
  const source: PhosphorRow["source"] =
    item.category === "dialog"
      ? "dialog"
      : item.category === "save"
        ? "save"
        : item.category === "planner" || actor === "needle"
          ? "needle"
          : "timeline";
  return {
    id: `tl-${item.event_id}`,
    tick: item.game_tick,
    category: item.category,
    title: item.title,
    summary: item.summary || item.actor || "No message.",
    severity: item.severity || "INFO",
    source,
    groupKey: `${item.category}|${item.title}|${item.summary || ""}`,
  };
}

function fromAction(item: ActionRow): PhosphorRow {
  const src = (item.source || "").toLowerCase();
  const isReflex = src.includes("reflex");
  const isNeedle = src.includes("needle") || src.includes("planner");
  const isExecutor = /executor|actionexecutor/.test(src) || /FAIL|ERROR|FAILED/.test(item.result);
  return {
    id: `act-${item.intent_id}`,
    tick: item.game_tick,
    category: item.category || "action",
    title: item.semantic || item.kind,
    summary: `${item.result}${item.target ? ` · ${item.target}` : ""}${item.source ? ` · ${item.source}` : ""}`,
    severity: item.result === "FAIL" || item.result === "ERROR" || item.result === "FAILED_VERIFIED" ? "WARNING" : "INFO",
    source: isReflex ? "action" : isNeedle ? "needle" : "action",
    stage: isReflex ? STAGE.reflex : isNeedle ? STAGE.needle : isExecutor ? STAGE.executor : STAGE.action,
    groupKey: `act|${item.intent_id}|${item.kind}|${item.result}|${item.target || ""}|${item.source || ""}`,
  };
}

function fromConcern(item: Concern): PhosphorRow {
  return {
    id: `cn-${item.key}`,
    tick: item.last_seen_tick,
    category: item.category || "concern",
    title: item.title,
    summary: item.summary,
    severity: item.severity,
    source: "concern",
    groupKey: `concern|${item.key}|${item.title}`,
  };
}

function fromAlert(item: AlertRow): PhosphorRow {
  return {
    id: `al-${item.alert_key}`,
    tick: null,
    category: item.category || item.normalized_kind || "alert",
    title: item.label,
    summary: item.normalized_kind || item.priority,
    severity: item.severity || item.priority || "INFO",
    source: "alert",
    groupKey: `alert|${item.alert_key}|${item.label}`,
  };
}

function fromCouncilStages(state: DashState): PhosphorRow[] {
  const council = state.council;
  if (!council?.present) return [];
  const cid = council.cycle_id || council.directive_id || "live";
  const tick = council.valid_until_tick ?? null;
  const rows: PhosphorRow[] = [];

  rows.push({
    id: `council-${cid}`,
    tick,
    category: "council",
    title: `Council ${council.status_label || "ACTIVE"}`,
    summary: [
      council.directive_id ? `directive ${council.directive_id}` : null,
      council.strategic_intent,
      council.install_source ? `install ${council.install_source}` : null,
    ]
      .filter(Boolean)
      .join(" · "),
    severity: council.failure_class ? "WARNING" : "INFO",
    source: "council",
    stage: STAGE.council,
    groupKey: `council|${cid}`,
  });

  const or = council.openrouter;
  if (or?.present) {
    const model = or.model || council.model || "openrouter";
    const callId = or.logical_call_id || cid;
    const tok =
      or.total_tokens != null
        ? `${or.total_tokens} tok`
        : [or.input_tokens, or.output_tokens].every((n) => n == null)
          ? null
          : `in ${or.input_tokens ?? "—"} / out ${or.output_tokens ?? "—"}`;
    const cost = or.reported_cost_usd != null ? `$${or.reported_cost_usd.toFixed(4)}` : null;
    const meta = [model, tok, cost, or.failure_class, or.outcome].filter(Boolean).join(" · ");

    rows.push({
      id: `or-req-${callId}`,
      tick,
      category: "openrouter",
      title: "MODEL INPUT",
      summary: or.request?.text
        ? `sanitized ${or.request.size ?? 0}B sha256=${(or.request.sha256 || "").slice(0, 12)}${or.request.truncated ? " truncated=true" : ""}${or.request_persisted ? " · persisted" : " · derived"} · ${meta}`
        : `NOT_STORED · ${meta}`,
      severity: or.failure_class ? "WARNING" : "INFO",
      source: "openrouter",
      stage: STAGE.openrouter,
      groupKey: `openrouter|req|${callId}`,
    });
    rows.push({
      id: `or-resp-${callId}`,
      tick,
      category: "openrouter",
      title: "MODEL RAW OUTPUT",
      summary: or.response?.text
        ? `sanitized ${or.response.size ?? 0}B sha256=${(or.response.sha256 || "").slice(0, 12)}${or.response.truncated ? " truncated=true" : ""} · ${meta}`
        : `empty · ${meta}`,
      severity: or.provider_success === false || or.failure_class ? "WARNING" : "INFO",
      source: "openrouter",
      stage: STAGE.openrouter + 1,
      groupKey: `openrouter|resp|${callId}`,
    });
    if (or.parsed_summary) {
      rows.push({
        id: `or-parsed-${callId}`,
        tick,
        category: "openrouter",
        title: "PARSED RESULT",
        summary: or.parsed_summary,
        severity: /INVALID|FAIL|BLOCK/i.test(or.parsed_summary) ? "WARNING" : "INFO",
        source: "openrouter",
        stage: STAGE.openrouter + 2,
        groupKey: `openrouter|parsed|${callId}`,
      });
    }
    if (or.product_summary) {
      rows.push({
        id: `or-product-${callId}`,
        tick,
        category: "openrouter",
        title: "PRODUCT RESULT",
        summary: or.product_summary,
        severity: "INFO",
        source: "openrouter",
        stage: STAGE.openrouter + 3,
        groupKey: `openrouter|product|${callId}`,
      });
    }
  }

  if (council.model_order_status || council.failure_class) {
    rows.push({
      id: `val-${cid}`,
      tick,
      category: "validation",
      title: "Council validation",
      summary: [council.model_order_status ? `order ${council.model_order_status}` : null, council.failure_class]
        .filter(Boolean)
        .join(" · "),
      severity:
        council.failure_class || /INVALID|BLOCK/i.test(council.model_order_status || "") ? "WARNING" : "INFO",
      source: "validation",
      stage: STAGE.validation,
      groupKey: `validation|${cid}`,
    });
  }

  if (council.install_source) {
    rows.push({
      id: `install-${cid}`,
      tick,
      category: "install",
      title: `Install ${council.install_source}`,
      summary: council.install_label || council.directive_id || "directive installed",
      severity: "INFO",
      source: "install",
      stage: STAGE.install,
      groupKey: `install|${cid}|${council.install_source}`,
    });
  }

  // Needle = local decision binding, never a fake provider event.
  if (council.needle_source || council.needle_source_id) {
    rows.push({
      id: `needle-${cid}`,
      tick,
      category: "needle",
      title: "Needle local decision",
      summary: [
        council.needle_source ? `source ${council.needle_source}` : null,
        council.needle_source_id ? `id ${council.needle_source_id}` : null,
        "local runtime — not OpenRouter",
      ]
        .filter(Boolean)
        .join(" · "),
      severity: "INFO",
      source: "needle",
      stage: STAGE.needle,
      groupKey: `needle|${cid}|${council.needle_source_id || council.needle_source || ""}`,
    });
  }

  return rows;
}

function matchesFilter(row: PhosphorRow, filter: FeedFilter): boolean {
  if (filter === "ALL") return true;
  if (filter === "CRITICAL") {
    const word = rowSeverity(row.severity);
    return word === "CRITICAL" || word === "DANGER";
  }
  const blob = `${row.category} ${row.title} ${row.summary} ${row.source}`.toLowerCase();
  if (filter === "COUNCIL") {
    return (
      row.source === "council" ||
      row.source === "validation" ||
      row.source === "install" ||
      /council|guardian|directive|arbiter/.test(blob)
    );
  }
  if (filter === "OPENROUTER") {
    return row.source === "openrouter" || /openrouter|provider/.test(blob);
  }
  if (filter === "NEEDLE") {
    return (
      row.source === "needle" ||
      (/needle|planner/.test(blob) && row.source !== "openrouter")
    );
  }
  if (filter === "REFLEX") return /reflex/.test(blob);
  if (filter === "ACTIONS") {
    return row.source === "action" || row.category === "action" || row.source === "verification";
  }
  if (filter === "SYSTEM") {
    return (
      row.source === "watchdog" ||
      row.source === "failure" ||
      row.source === "save" ||
      /watchdog|save|lifecycle|system|failure/.test(blob)
    );
  }
  return true;
}

function protectedFromCollapse(row: PhosphorRow): boolean {
  const word = rowSeverity(row.severity);
  if (word === "CRITICAL" || word === "DANGER") return true;
  const blob = `${row.title} ${row.summary} ${row.category}`;
  return NEVER_COLLAPSE.test(blob);
}

/** Drop duplicate source identities first (stable id). */
export function dedupByIdentity(rows: PhosphorRow[]): PhosphorRow[] {
  const seen = new Set<string>();
  const out: PhosphorRow[] = [];
  for (const row of rows) {
    if (seen.has(row.id)) continue;
    seen.add(row.id);
    out.push(row);
  }
  return out;
}

/** Collapse identical ALREADY_SATISFIED lines client-side (×N). Never merges protected events. */
export function groupAlreadySatisfied(rows: PhosphorRow[]): PhosphorRow[] {
  const out: PhosphorRow[] = [];
  const satisfiedIndex = new Map<string, number>();
  for (const row of rows) {
    const isSatisfied = /ALREADY_SATISFIED/i.test(row.title) || /ALREADY_SATISFIED/i.test(row.summary);
    if (isSatisfied && !protectedFromCollapse(row)) {
      const key = row.groupKey || `${row.title}|${row.summary}`;
      const existing = satisfiedIndex.get(key);
      if (existing !== undefined) {
        const prior = out[existing];
        prior.count = (prior.count ?? 1) + 1;
        prior.id = `${prior.id}-g${prior.count}`;
        continue;
      }
      satisfiedIndex.set(key, out.length);
      out.push({ ...row, count: 1 });
      continue;
    }
    out.push(row);
  }
  return out;
}

export function buildPhosphorRows(state: DashState): PhosphorRow[] {
  const rows: PhosphorRow[] = [
    ...state.timeline.map(fromTimeline),
    ...state.actions.map(fromAction),
    ...state.concerns.map(fromConcern),
    ...state.alerts.map(fromAlert),
    ...fromCouncilStages(state),
  ];
  if (state.dialogs.instrumented && state.dialogs.status !== "NONE") {
    rows.unshift({
      id: "dialog-live",
      tick: state.dialogs.first_seen_tick,
      category: "dialog",
      title: state.dialogs.title || state.dialogs.dialog_class || state.dialogs.status,
      summary: `status ${state.dialogs.status} · type ${state.dialogs.dialog_type ?? "—"}`,
      severity: ["DETECTED", "RESOLVING", "ESCALATED", "FAILED_SAFE"].includes(state.dialogs.status)
        ? "WARNING"
        : "INFO",
      source: "dialog",
    });
  }
  for (const fail of state.watchdog.recent_failures || []) {
    rows.push({
      id: `fail-${fail.failure_id}`,
      tick: fail.game_tick,
      category: fail.category || "failure",
      title: fail.component || "watchdog",
      summary: `${fail.message || fail.category}${fail.fallback_used ? ` · fallback ${fail.fallback_used}` : ""}${
        fail.occurrence_count > 1 ? ` ×${fail.occurrence_count}` : ""
      }`,
      severity: fail.severity || "WARNING",
      source: "failure",
      groupKey: `fail|${fail.failure_id}|${fail.component}|${fail.message || fail.category}`,
    });
  }
  if (state.lifecycle.last_verified_save) {
    rows.push({
      id: "save-last",
      tick: state.lifecycle.last_save_tick,
      category: "save",
      title: state.lifecycle.last_verified_save,
      summary: `Verified save · tick ${state.lifecycle.last_save_tick ?? "—"}`,
      severity: "INFO",
      source: "save",
      stage: STAGE.verification,
    });
  }
  const sorted = dedupByIdentity(rows).sort((a, b) => {
    const tickDelta = (b.tick ?? -1) - (a.tick ?? -1);
    if (tickDelta !== 0) return tickDelta;
    return stageFor(a) - stageFor(b);
  });
  return groupAlreadySatisfied(sorted);
}

export function PhosphorFeed({ state }: { state: DashState }) {
  const [filter, setFilter] = useState<FeedFilter>("ALL");
  const rows = useMemo(() => buildPhosphorRows(state), [state]);
  const visible = useMemo(() => rows.filter((row) => matchesFilter(row, filter)), [rows, filter]);

  return (
    <section className="phosphor-terminal" data-testid="phosphor-feed" aria-label="Colony feed">
      <header className="phosphor-head">
        <div>
          <span className="micro">Terminal</span>
          <strong>FEED</strong>
        </div>
        <p className="dim">
          Sole detailed event home · council · openrouter · needle · reflex · actions · system
        </p>
      </header>
      <div className="phosphor-filters" role="toolbar" aria-label="Feed filter">
        {FILTERS.map((item) => (
          <button
            key={item}
            type="button"
            className={filter === item ? "phos-chip active" : "phos-chip"}
            aria-pressed={filter === item}
            onClick={() => setFilter(item)}
          >
            {item}
          </button>
        ))}
      </div>
      <div className="phosphor-scroll" data-testid="phosphor-scroll">
        {visible.length === 0 ? (
          <p className="phosphor-empty">No rows for this filter.</p>
        ) : (
          visible.map((row) => {
            const band = rowSeverity(row.severity);
            const countSuffix = row.count && row.count > 1 ? ` ×${row.count}` : "";
            return (
              <article key={row.id} className={`phosphor-row sev-${band}`} data-source={row.source}>
                <span className="phosphor-meta">
                  T{row.tick ?? "—"} · {row.category} · <span className="phosphor-sev">{band}</span>
                  {countSuffix ? <span className="phosphor-count">{countSuffix}</span> : null}
                </span>
                <strong>
                  {row.title}
                  {countSuffix}
                </strong>
                <span className="phosphor-sum">{row.summary}</span>
              </article>
            );
          })
        )}
      </div>
    </section>
  );
}
