import { useEffect, useState } from "react";
import { OverviewScreen } from "./screens/OverviewScreen";

type Tab = "Overview" | "Entities" | "Connectors";

export function App() {
  const [tab, setTab] = useState<Tab>("Overview");
  const [theme, setTheme] = useState<"light" | "dark">("light");

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);

  return <div className="app-shell">
    <header className="topbar">
      <a className="brand" href="/jm/dashboard/" aria-label="Judgment Memory dashboard">
        <span className="brand-mark" aria-hidden="true">JM</span><span>Judgment Memory</span>
      </a>
      <div className="topbar-actions"><span className="eyebrow">Management dashboard</span>
        <button className="theme-button" type="button" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>
          {theme === "light" ? "Dark mode" : "Light mode"}
        </button>
      </div>
    </header>
    <nav className="tabs" aria-label="Dashboard sections">
      {(["Overview", "Entities", "Connectors"] as Tab[]).map((item) =>
        <button className={tab === item ? "tab active" : "tab"} key={item} type="button" onClick={() => setTab(item)}>{item}</button>)}
    </nav>
    <main className="content">
      {tab === "Overview" ? <OverviewScreen /> : <section className="empty-state panel">
        <span className="section-kicker">Coming next</span><h1>{tab}</h1>
        <p>This dashboard surface is being prepared for the next JM release.</p>
      </section>}
    </main>
  </div>;
}
