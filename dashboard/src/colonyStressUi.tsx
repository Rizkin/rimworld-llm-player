/** SVG/CSS stress gauge and subsystem strip — no chart libraries. */

import type { ColonyStress, StressDomain } from "./colonyStress";

export function StressGauge({ stress }: { stress: ColonyStress }) {
  const score = stress.score;
  const band = stress.band;
  const pct = score == null ? 0 : score;
  const r = 54;
  const c = 2 * Math.PI * r;
  const dash = (pct / 100) * c;
  return (
    <div className={`stress-gauge band-${band.toLowerCase()}`} data-testid="colony-stress-gauge" data-band={band}>
      <div className="stress-gauge-ring" aria-hidden="true">
        <svg viewBox="0 0 140 140" className="stress-ring-svg">
          <circle className="stress-ring-track" cx="70" cy="70" r={r} />
          <circle
            className="stress-ring-value"
            cx="70"
            cy="70"
            r={r}
            strokeDasharray={`${dash} ${c}`}
            transform="rotate(-90 70 70)"
          />
        </svg>
        <div className="stress-gauge-readout">
          {stress.insufficient || score == null ? (
            <>
              <strong className="stress-na">—</strong>
              <span className="micro">INSUFFICIENT DATA</span>
            </>
          ) : (
            <>
              <strong data-testid="colony-stress-score">{score}</strong>
              <span className="micro" data-testid="colony-stress-band">
                {band}
              </span>
            </>
          )}
        </div>
      </div>
      <div className="stress-gauge-meta">
        <p className="micro">Colony stress</p>
        <p className="dim" data-testid="colony-stress-coverage">
          Coverage {stress.coverage_pct}% · browser-only
        </p>
        {stress.top_contributors.length > 0 ? (
          <ul className="stress-contributors" data-testid="colony-stress-contributors">
            {stress.top_contributors.map((row) => (
              <li key={row.id}>
                {row.label} · pressure {Math.round(row.pressure)}
              </li>
            ))}
          </ul>
        ) : (
          <p className="dim">Top contributors unavailable until coverage ≥ 60%.</p>
        )}
      </div>
    </div>
  );
}

export function SubsystemStrip({ domains }: { domains: StressDomain[] }) {
  return (
    <div className="subsystem-strip" data-testid="subsystem-strip">
      {domains.map((d) => {
        const tone =
          d.trust === "UNKNOWN"
            ? "unknown"
            : (d.pressure as number) >= 76
              ? "critical"
              : (d.pressure as number) >= 51
                ? "elevated"
                : (d.pressure as number) >= 26
                  ? "watch"
                  : "stable";
        const width = d.pressure == null ? 0 : d.pressure;
        return (
          <article key={d.id} className={`subsystem-cell tone-${tone}`} data-testid={`subsystem-${d.id}`}>
            <header className="row">
              <strong>{d.label}</strong>
              <span className="micro">
                {d.trust === "UNKNOWN" ? "UNKNOWN" : `${Math.round(d.pressure as number)}`}
              </span>
            </header>
            <div className="subsystem-bar" aria-hidden="true">
              <span style={{ width: `${width}%` }} />
            </div>
            <p className="dim">{d.note}</p>
          </article>
        );
      })}
    </div>
  );
}

export function GuardianPressureBars({
  items,
}: {
  items: Array<{ id: string; label: string; pressure: number | null; icon: string; severity: string | null }>;
}) {
  return (
    <div className="guardian-pressure" data-testid="guardian-pressure-bars">
      {items.map((g) => (
        <div key={g.id} className="guardian-pressure-row" data-testid={`guardian-pressure-${g.id}`}>
          <img src={g.icon} alt="" className="guardian-icon-sm" width={18} height={18} />
          <span className="guardian-pressure-label">{g.label}</span>
          <div className="subsystem-bar" aria-hidden="true">
            <span style={{ width: `${g.pressure ?? 0}%` }} />
          </div>
          <span className="micro">{g.severity ?? "—"}</span>
        </div>
      ))}
    </div>
  );
}
