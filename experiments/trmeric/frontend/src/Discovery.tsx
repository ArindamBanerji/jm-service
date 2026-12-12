import { useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import {
  api,
  errorText,
  label,
  type Enterprise,
  type Rank,
  type Summary,
} from "./api";
import { FactorRankingChart } from "./components/FactorRankingChart";
import { symbols } from "./Dashboard";
export function Discovery({
  enterprise,
  enterprises,
  summary,
  select,
}: {
  enterprise: string;
  enterprises: Enterprise[];
  summary: Summary;
  select: (s: string) => void;
}) {
  const [selected, setSelected] = useState<Rank[]>(),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setSelected(undefined);
    setError("");
    api<{ ranking: Rank[] }>("factor-importance/" + enterprise)
      .then((r) => active && setSelected(r.ranking))
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [enterprise]);
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Factor discovery</h1>
          <p>Which factors distinguish the actions each enterprise takes?</p>
        </div>
        <span className="context">
          EX-2 · {summary["EX-2"].trained} decisions per enterprise
        </span>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="insight">
        <strong>Same 6 factors.</strong> Different enterprises discover
        different hierarchies from their own verified outcomes.
      </div>
      <div className="cards">
        {enterprises.map((e, i) => {
          const Icon = symbols[i];
          const ranks =
            e.name === enterprise && selected
              ? selected
              : summary["EX-2"].rankings[e.name] ?? [];
          return (
            <section
              key={e.name}
              className={
                "panel padded rank-panel palette-" +
                i +
                (enterprise === e.name ? " selected" : "")
              }
            >
              <div className="enterprise-top">
                <span className="org-icon">
                  <Icon size={22} />
                </span>
                <button
                  className="icon-button"
                  onClick={() => select(e.name)}
                  aria-label={"Focus " + e.name}
                >
                  <ArrowUpRight size={16} />
                </button>
              </div>
              <h2>{e.name}</h2>
              {ranks.length > 0 && <div className="rank-leader">
                <small>Leading factor</small>
                <strong>{label(ranks[0].factor)}</strong>
                <span>{ranks[0].importance.toFixed(4)} variance</span>
              </div>}
              <FactorRankingChart ranking={ranks} />
            </section>
          );
        })}
      </div>
      <p className="chart-note">
        Bar length measures variance between action centroids. Higher variance
        indicates a stronger distinction between actions.
      </p>
    </>
  );
}
