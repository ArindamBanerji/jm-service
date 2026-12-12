import { useEffect, useState } from "react";
import { ChevronDown, ReceiptText } from "lucide-react";
import { api, errorText, label, pct, type Summary, type Transfer } from "./api";
import {
  CurveChart,
  Legend,
  learningLines,
  type Series,
} from "./components/Charts";
import { FactorRankingChart } from "./components/FactorRankingChart";
const questions = [
  "Does it improve portfolio accuracy?",
  "How does it discover what matters?",
  "What happens when strategy changes?",
  "How do dependencies propagate?",
  "Can we reuse another division’s learning?",
];
const transferLines: Series[] = [
  { key: "cold", name: "Cold start", color: "var(--baseline)", dashed: true },
  { key: "novatech", name: "NovaTech", color: "var(--ochre)" },
  { key: "blended", name: "Blended", color: "var(--line)" },
  { key: "jm", name: "JM hosted", color: "var(--purple)" },
];
export function Evidence({
  summary,
  enterprise,
}: {
  summary: Summary;
  enterprise: string;
}) {
  const [transfer, setTransfer] = useState<Transfer[]>(summary["EX-5"].series),
    [error, setError] = useState("");
  useEffect(() => {
    let ok = true;
    api<{ series: Transfer[] }>("transfer/comparison")
      .then((r) => ok && setTransfer(r.series))
      .catch((e) => ok && setError(errorText(e)));
    return () => {
      ok = false;
    };
  }, []);
  const one = summary["EX-1"],
    two = summary["EX-2"],
    three = summary["EX-3"],
    four = summary["EX-4"];
  const last = one.series.at(-1), leader = two.rankings[enterprise]?.[0];
  const firstTransfer = transfer[0], lastTransfer = transfer.at(-1);
  const delta = firstTransfer ? (firstTransfer.blended - firstTransfer.cold) * 100 : null;
  const spread = lastTransfer && (Math.max(lastTransfer.cold, lastTransfer.blended, lastTransfer.novatech) - Math.min(lastTransfer.cold, lastTransfer.blended, lastTransfer.novatech)) * 100;
  const keys = [
    last ? pct(last.gae_mean) : "Accuracy unavailable",
    leader ? label(leader.factor) : "Ranking unavailable",
    pct(three.pre) + " → " + pct(three.post),
    four.changed + " of " + four.total,
    delta == null ? "Transfer unavailable" : (delta >= 0 ? "+" : "") + delta.toFixed(1) + " pp",
  ];
  const captions = [
    one.crossing == null ? "No recorded checkpoint exceeded 80%." : "Mean held-out accuracy first exceeded 80% after " +
      one.crossing +
      " training decisions.",
    !leader ? "No factor ranking was recorded for this enterprise." : "This factor separated actions most strongly at " +
      enterprise +
      " after " +
      two.trained +
      " verified decisions.",
    three.latency == null ? "No closure was observed after the break." : "The first category gate closed " +
      three.latency +
      " decisions after the regime break.",
    "Downstream actions changed after the simulated stall, including " +
      four.direct_changed +
      " direct dependent.",
    lastTransfer && spread != null ? `Blended minus cold at the first checkpoint. At decision ${lastTransfer.decisions}, the three local arms span ${spread.toFixed(1)} percentage points.` : "No transfer checkpoints were recorded.",
  ];
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Evidence FAQ</h1>
          <p>
            Five CIO questions, answered with measured outcomes from the
            synthetic portfolio.
          </p>
        </div>
      </div>
      <div className="faq">
        {questions.map((q, i) => (
          <details key={q} open={i === 0 || undefined}>
            <summary>
              <span className="exp">EX-{i + 1}</span>
              <strong>{q}</strong>
              <ChevronDown size={18} />
            </summary>
            <div className="answer">
              <strong className="answer-value">{keys[i]}</strong>
              <p>{captions[i]}</p>
              {i === 0 && (
                <>
                  <Legend lines={learningLines} />
                  <CurveChart data={one.series} lines={learningLines} />
                </>
              )}
              {i === 1 && (
                <FactorRankingChart ranking={two.rankings[enterprise] ?? []} />
              )}
              {i === 2 && (
                <>
                  <p className="quiet">
                    Rolling 20-decision accuracy · break at decision{" "}
                    {three.break_at}
                  </p>
                  <CurveChart
                    data={three.series}
                    lines={[
                      {
                        key: "accuracy",
                        name: "Rolling accuracy",
                        color: "var(--line)",
                      },
                    ]}
                    breakAt={three.break_at}
                  />
                </>
              )}
              {i === 3 && <p className="roadmap">{four.label}</p>}
              {i === 4 && (
                <>
                  {error && <p role="alert">{error}</p>}
                  <Legend lines={transferLines} />
                  <CurveChart data={transfer} lines={transferLines} />
                </>
              )}
              <a className="data-link" download={`trmeric-ex${i + 1}-evidence.json`}
                href={"data:application/json;charset=utf-8," + encodeURIComponent(JSON.stringify(summary[`EX-${i + 1}` as keyof Summary], null, 2))}>
                Download plotted evidence
              </a>
            </div>
          </details>
        ))}
      </div>
      <div className="pricing">
        <div className="panel-title">
          <ReceiptText size={20} />
          <h2>Pilot pricing</h2>
        </div>
        <p>
          <strong>$0.02</strong> per scored decision. No seat fees. No GPU. Your
          data stays with you.
        </p>
        <small>
          Illustrative pilot terms. Hosted scoring uses the six normalized
          factor values.
        </small>
      </div>
    </>
  );
}
