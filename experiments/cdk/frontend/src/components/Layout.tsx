import fixedOps from "../data/fixed_ops.json";
import type { ReactNode } from "react";
import { meta } from "../data";

export const tabs = [
  { id: "fleet", label: "Fleet Overview" },
  { id: "fixedops", label: "Fixed Ops" },
  { id: "evidence", label: "Evidence" },
  { id: "transfer", label: "Transfer" },
  { id: "recall", label: "Recall" },
  { id: "ledger", label: "Ledger" },
] as const;
export type TabId = (typeof tabs)[number]["id"];

export function Layout({
  active,
  children,
}: {
  active: TabId | null;
  children: ReactNode;
}) {
  function navigate(tab: TabId) {
    if (location.hash !== `#${tab}`) location.hash = tab;
  }

  return (
    <>
      <a
        className="skip"
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("content")?.focus();
        }}
      >
        Skip to content
      </a>
      <header className="mast">
        <div className="wrap mast-inner">
          <a href="#fleet" className="brand" aria-label="CDK Fixed Operations Intelligence home">
            <span className="brand-mark" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            RGI
          </a>
          <span className="divider" />
          <div className="demo-title"><strong>CDK Fixed Operations Intelligence</strong><small>Powered by RGI · Judgment Memory</small></div>
          <span className="version-badge">v{meta.version}</span>
          <span className="rooftops">{fixedOps.storeGates.map(({ store }) => store).join(" \u00b7 ")}</span>
          <span className="sim">
            <i /> Simulation
          </span>
        </div>
      </header>
      <nav className="screen-navigation" aria-label="Demo screens">
        <div className="wrap tabbar" role="tablist" aria-label="Demo screens">
          {tabs.map((tab) => (
            <a
              key={tab.id}
              id={`tab-${tab.id}`}
              href={"#" + tab.id}
              role="tab"
              onClick={(event) => { event.preventDefault(); navigate(tab.id); }}
              aria-selected={tab.id === active}
              aria-current={tab.id === active ? "page" : undefined}
              tabIndex={tab.id === (active ?? "fleet") ? 0 : -1}
              onKeyDown={(event) => {
                if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
                event.preventDefault();
                const index = tabs.findIndex((item) => item.id === event.currentTarget.id.slice(4));
                const next = event.key === "Home" ? 0
                  : event.key === "End" ? tabs.length - 1
                  : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
                navigate(tabs[next].id);
                document.querySelector<HTMLAnchorElement>(`.tabbar a[href="#${tabs[next].id}"]`)?.focus();
              }}
            >
              {tab.label}
            </a>
          ))}
        </div>
        <div className="wrap mobile-tab-select">
          <label htmlFor="screen-select">Screen</label>
          <select id="screen-select" value={active ?? ""} onChange={(event) => navigate(event.target.value as TabId)}>
            {!active && <option value="" disabled>Choose a screen</option>}
            {tabs.map((tab) => <option value={tab.id} key={tab.id}>{tab.label}</option>)}
          </select>
        </div>
      </nav>
      <main className="wrap" id="content" tabIndex={-1} aria-labelledby={active ? `tab-${active}` : undefined}>
        {children}
      </main>
      <footer>
        <div className="wrap foot">
          <a href="#gap">The Gap</a><a href="#live">Live Scoring</a>
          <span>Source · RGI simulation artifacts</span>
          <span>
            Run {meta.panels.join(", ") || "unavailable"} · Seeds{" "}
            {meta.seeds.join(" / ") || "unavailable"}
          </span>
          <span title={meta.code_revision ?? ""}>
            Recorded revision ·{" "}
            {meta.code_revision
              ?.split(", ")
              .map((r) => r.slice(0, 9))
              .join(" / ") ?? "Unavailable"}
          </span>
        </div>
      </footer>
    </>
  );
}
