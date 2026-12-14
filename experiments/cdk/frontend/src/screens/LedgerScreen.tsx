import { useMemo, useState } from "react";
import rawLedger from "../data/ledger.json";

type LedgerRow = (typeof rawLedger.rows)[number];
type SortKey = keyof LedgerRow;
const money = (value: number) => "$" + value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percent = (value: number) => (value * 100).toFixed(1) + "%";

export function LedgerScreen() {
  const [sort, setSort] = useState<SortKey>("date");
  const [ascending, setAscending] = useState(true);
  const rows = useMemo(() => [...rawLedger.rows].sort((left, right) => {
    if (sort === "attributed") return (ascending ? 1 : -1) * (left.attributed - right.attributed);
    const a = String(left[sort] ?? ""), b = String(right[sort] ?? "");
    return (ascending ? 1 : -1) * a.localeCompare(b, undefined, { numeric: true });
  }), [ascending, sort]);
  const chooseSort = (key: SortKey) => {
    if (sort === key) setAscending((value) => !value);
    else { setSort(key); setAscending(true); }
  };
  const summary = rawLedger.summary;
  const columns: Array<[SortKey, string]> = [["date", "Date"], ["receiptId", "Receipt"], ["category", "Category"], ["action", "Action"], ["outcome", "Outcome"], ["roNumber", "RO #"], ["attributed", "Attributed $"], ["method", "Method"]];
  return <>
    <div className="ledger-heading"><div><span className="eyebrow">CDK-10 · DECISION LEDGER</span><h2>What the month owes you</h2><p>Every modeled dollar traces from a scored receipt to a verified outcome and RO.</p></div><span className="evidence-tag">MODELED</span></div>
    <div className="ledger-summary" aria-label="Monthly ledger summary">
      <div><small>Appointments</small><strong>{summary.totalAppointments.toLocaleString()}</strong><span>{summary.holdoutCount} holdout · {summary.scoredCount.toLocaleString()} scored</span></div>
      <div><small>Gross attributed</small><strong>{money(summary.grossAttributedDollars)}</strong><span>Holdout baseline</span></div>
      <div><small>Scoring cost</small><strong>{money(summary.scoringCostDollars)}</strong><span>{summary.scoredCount} × $0.02</span></div>
      <div><small>Net recovery</small><strong>{money(summary.netAttributedDollars)}</strong><span>Gross − scoring cost</span></div>
    </div>
    <div className="two-panel ledger-panels">
      <article className="card panel"><h3>Holdout baseline</h3><p>{summary.holdoutCount} unscored appointments establish the counterfactual.</p><div className="compare"><b>{percent(summary.holdoutNoShowRate)} holdout no-show</b><b>{percent(summary.scoredNoShowRate)} scored no-show</b></div><p className="ledger-delta">Delta {(summary.noShowDelta * 100).toFixed(2)} percentage points fewer no-shows in scored decisions.</p></article>
      <article className="card panel zero-week"><h3>Zero-dollar week</h3><p><b>{rawLedger.zeroDollarWeek.week}</b> · gate CLOSED</p><strong>$0.00 attributed</strong><small>Automation paused while the gate is closed. The accountable zero remains in the ledger.</small></article>
    </div>
    <article className="card panel ledger-table-panel"><div className="drilldown-head"><div><h3>Monthly ledger</h3><p>Showing 15 representative rows from the 1,240-decision modeled envelope.</p></div><span className="evidence-tag">RO TRACEABLE</span></div><div className="table-scroll"><table className="ledger-table"><thead><tr>{columns.map(([key, label]) => <th key={key} aria-sort={sort === key ? (ascending ? "ascending" : "descending") : undefined}><button type="button" onClick={() => chooseSort(key)}>{label} {sort === key ? (ascending ? "↑" : "↓") : ""}</button></th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={(row.receiptId ?? "holdout") + "-" + index}><td>{row.date}</td><td>{row.receiptId ?? "No receipt"}</td><td>{row.category}</td><td>{row.action}</td><td>{row.outcome}</td><td>{row.roNumber ?? "—"}</td><td>{money(row.attributed)}</td><td>{row.method}</td></tr>)}</tbody></table></div></article>
    <article className="card panel ledger-faq"><h3>How attribution works</h3><div className="ledger-methods"><p><b>Backfill filled</b> · a no-show leaves capacity and a modeled walk-in RO fills it.</p><p><b>Might have shown</b> · extra confirmation preceded a show, so attribution is $0 without counterfactual proof.</p><p><b>Slot improvement</b> · an RO value is weighted by one minus the holdout show probability.</p><p><b>Scoring cost</b> · every scored decision carries $0.02. Holdouts carry no receipt or scoring cost.</p></div></article>
    <section className="ledger-trend" aria-label="Three month modeled net recovery trend"><h3>Three-month modeled trend</h3>{rawLedger.trend.map((item) => <div className="trend-row" key={item.month}><b>{item.month}</b><span style={{ width: Math.max(8, item.net / rawLedger.trend[2].net * 100) + "%" }} /><strong>{money(item.net)} net</strong></div>)}</section>
  </>;
}
