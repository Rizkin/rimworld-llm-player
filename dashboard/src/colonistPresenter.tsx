import { useState } from "react";
import { healthLabel, pct, pawnRisks } from "./model";
import type { Colonist, DashState } from "./types";

/** Projection has no pawn image field — never call RIMAPI from the browser. */
export const LIVE_PAWN_PORTRAIT_AVAILABLE = false as const;

export const COLONIST_FALLBACK_SRC = "/assets/colonists/colonist-fallback.svg";

export type SilhouetteRole = "medic" | "fighter" | "worker" | "scholar" | "colonist";

/** Static SVG under public/assets/colonists — onError re-points at the same fallback. */
export function ColonistFallbackSilhouette({ className }: { className?: string }) {
  const [src, setSrc] = useState(COLONIST_FALLBACK_SRC);
  return (
    <img
      className={className ?? "colonist-sil-img"}
      src={src}
      width={48}
      height={48}
      alt=""
      aria-hidden="true"
      data-portrait="FIXED_FALLBACK"
      onError={() => {
        if (src !== COLONIST_FALLBACK_SRC) setSrc(COLONIST_FALLBACK_SRC);
      }}
    />
  );
}

export function silhouetteRoleFor(pawn: Colonist): SilhouetteRole {
  const roles = [...pawn.role.primary_roles, ...(pawn.role.secondary_roles ?? [])].map((r) => r.toLowerCase());
  const joined = roles.join(" ");
  if (/medic|doctor|care/.test(joined)) return "medic";
  if (/combat|shoot|melee|fighter|draft|hunter/.test(joined)) return "fighter";
  if (/research|science|intellectual/.test(joined)) return "scholar";
  if (/cook|plant|construct|mine|haul|craft|work/.test(joined)) return "worker";
  if (pawn.drafted) return "fighter";
  return "colonist";
}

function topSkills(pawn: Colonist, limit = 3): string[] {
  return pawn.skills.filter(Boolean).slice(0, limit);
}

export function ColonistVisualCard({ pawn }: { pawn: Colonist }) {
  const roles = [...pawn.role.primary_roles, ...(pawn.role.secondary_roles ?? [])];
  const risks = pawnRisks(pawn);
  const silhouette = silhouetteRoleFor(pawn);
  const skills = topSkills(pawn);

  return (
    <article className="colonist-visual" data-colonist={pawn.pawn_id} data-silhouette={silhouette}>
      <div className={`colonist-sil tone-${silhouette}`} aria-hidden="true">
        <ColonistFallbackSilhouette />
      </div>
      <div className="colonist-body">
        <div className="row">
          <strong>{pawn.name}</strong>
          <span className="micro">{roles[0] ?? silhouette}</span>
        </div>
        <p>
          health <span className="label-text">{healthLabel(pawn)}</span>
          {" · "}mood <span className="label-text">{pct(pawn.mood)}</span>
          {" · "}hunger <span className="label-text">{pct(pawn.hunger)}</span>
        </p>
        <p>
          drafted{" "}
          <span className="label-text">{pawn.drafted === null ? "unknown" : pawn.drafted ? "yes" : "no"}</span>
          {" · "}role <span className="label-text">{roles[0] ?? "unassigned"}</span>
        </p>
        <div className="chips">
          {skills.length === 0 ? (
            <span className="chip">skills unknown</span>
          ) : (
            skills.map((skill) => (
              <span key={skill} className="chip">
                {skill}
              </span>
            ))
          )}
        </div>
        <p className="dim">risks {risks.length ? risks.join(" · ") : "none flagged"}</p>
      </div>
    </article>
  );
}

export function ColonyRoster({
  people,
  foodDays,
  population,
}: {
  people: Colonist[];
  foodDays: number | null;
  population: number | null;
}) {
  return (
    <div className="page-stack" data-testid="colony-page">
      <section className="colony-summary glow-card" data-card="colony-summary">
        <span className="micro">Colony</span>
        <h2>Roster</h2>
        <p className="summary">
          {people.length
            ? `${people.length} colonists · pop ${population ?? "—"} · food ${foodDays == null ? "—" : `${foodDays.toFixed(1)}d`}`
            : "No colonist snapshot."}
        </p>
      </section>
      {people.length === 0 ? (
        <p className="dim">No colonist snapshot.</p>
      ) : (
        <div className="colonist-visual-grid" data-testid="colonist-visual-grid">
          {people.map((pawn) => (
            <ColonistVisualCard key={pawn.pawn_id} pawn={pawn} />
          ))}
        </div>
      )}
    </div>
  );
}

export function ColonyPageFromState({ state }: { state: DashState }) {
  return (
    <ColonyRoster people={state.colonists} foodDays={state.game.food_days} population={state.game.population} />
  );
}
