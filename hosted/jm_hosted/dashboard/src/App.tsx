import { useEffect, useState } from "react";
import { OverviewScreen } from "./screens/OverviewScreen";
import { EntitiesScreen } from "./screens/EntitiesScreen";

type Tab = "Overview" | "Entities" | "Connectors";
const tabs: Tab[] = ["Overview", "Entities", "Connectors"];

function tabFromHash(): Tab {
  const value = window.location.hash.slice(1).toLowerCase();
  return value === "entities" ? "Entities" : value === "connectors" ? "Connectors" : "Overview";
}

export function App() {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  const [theme, setTheme] = useState<"light" | "dark">("light");

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => {
    const onHashChange = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const selectTab = (next: Tab) => {
    setTab(next);
    window.history.replaceState(null, "", `#${next.toLowerCase()}`);
  };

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
      {tabs.map((item) =>
        <button className={tab === item ? "tab active" : "tab"} key={item} type="button" onClick={() => selectTab(item)}>{item}</button>)}
    </nav>
    <main className="content">
      {tab === "Overview" ? <OverviewScreen /> : tab === "Entities" ? <EntitiesScreen /> : <section className="empty-state panel">
        <span className="section-kicker">Coming next</span><h1>{tab}</h1>
        <p>This dashboard surface is being prepared for the next JM release.</p>
      </section>}
    </main>
  </div>;
}
