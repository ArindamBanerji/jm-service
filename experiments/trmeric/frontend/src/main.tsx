import { createRoot } from "react-dom/client";
import { useEffect, useState, useSyncExternalStore } from "react";
import {
  api,
  errorText,
  type Enterprise,
  connect,
  type Summary,
  activeMode, subscribeMode, connectionNotice,
} from "./api";
import { TrmericShell, tabs, type Tab } from "./components/TrmericShell";
import { Dashboard } from "./Dashboard";
import { Scoring, type LogEntry } from "./Scoring";
import { Discovery } from "./Discovery";
import { Propagation } from "./Propagation";
import { Evidence } from "./Evidence";
import "./styles.css";
function currentTab(): Tab {
  return tabs.find((t) => "#" + t.id === location.hash)?.id ?? "dashboard";
}
function App() {
  const [tab, setTab] = useState<Tab>(currentTab),
    [selected, setSelected] = useState(
      () => localStorage.getItem("trmeric.enterprise") || "NovaTech"
    );
  const [data, setData] = useState<Enterprise[]>([]),
    [summary, setSummary] = useState<Summary>();
  const mode = useSyncExternalStore(subscribeMode, activeMode);
  const [error, setError] = useState(""),
    [attempt, setAttempt] = useState(0),
    [log, setLog] = useState<LogEntry[]>([]);
  useEffect(() => {
    const handler = () => setTab(currentTab());
    window.addEventListener("hashchange", handler);
    return () => window.removeEventListener("hashchange", handler);
  }, []);
  useEffect(() => {
    let active = true;
    connect().then(() => Promise.all([
      api<Enterprise[]>("enterprises"), api<Summary>("experiments/summary"),
    ]))
      .then(([orgs, evidence]) => {
        if (active) {
          setData(orgs);
          setSummary(evidence);
          setError("");
        }
      })
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [attempt, mode]);
  function select(e: string) {
    setSelected(e);
    localStorage.setItem("trmeric.enterprise", e);
  }
  const enterprise = data.some((e) => e.name === selected)
    ? selected
    : data[0]?.name ?? selected;
  if (!summary || !data.length)
    return (
      <main className="wrap loading">
        <h1>Trmeric</h1>
        {error ? (
          <>
            <p role="alert">Portfolio adapter unavailable. {error}</p>
            <button className="primary" onClick={() => setAttempt(attempt + 1)}>
              Retry connection
            </button>
          </>
        ) : (
          <p>{summary ? "No enterprises available." : "Loading portfolio…"}</p>
        )}
      </main>
    );
  return (
    <TrmericShell
      active={tab}
      enterprise={enterprise}
      enterprises={data}
      mode={mode}
      onSelect={select}
    >
      {connectionNotice() && <p className="notice" role="status">{connectionNotice()}</p>}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {tab === "dashboard" && (
        <Dashboard
          enterprises={data}
          summary={summary}
          open={(e) => {
            select(e);
            location.hash = "scoring";
          }}
        />
      )}
      {tab === "scoring" && (
        <Scoring
          key={enterprise}
          enterprise={enterprise}
          mode={mode}
          log={log}
          record={(e) => setLog((v) => [e, ...v].slice(0, 5))}
          refresh={() => setAttempt((a) => a + 1)}
        />
      )}
      {tab === "discovery" && (
        <Discovery
          enterprise={enterprise}
          enterprises={data}
          summary={summary}
          select={select}
        />
      )}
      {tab === "propagation" && (
        <Propagation key={enterprise} enterprise={enterprise} select={select} />
      )}
      {tab === "evidence" && (
        <Evidence summary={summary} enterprise={enterprise} />
      )}
    </TrmericShell>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
