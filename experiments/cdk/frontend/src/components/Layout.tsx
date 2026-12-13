import type { ReactNode } from "react";
import { meta } from "../data";

export const tabs = [
  { id: "gap", label: "The Gap", icon: "▥" },
  { id: "fleet", label: "Five Rooftops", icon: "▦" },
  { id: "live", label: "Live Scoring", icon: "▷" },
  { id: "transfer", label: "Transfer", icon: "⇄" },
  { id: "evidence", label: "Evidence", icon: "✓" },
] as const;
export function Layout({
  active,
  children,
}: {
  active: string;
  children: ReactNode;
}) {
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
          <a href="#gap" className="brand" aria-label="RGI dealer pilot home">
            <span className="brand-mark" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            RGI
          </a>
          <span className="divider" />
          <span className="pilot">RGI Fixed Ops · Simulated Dealer Group</span>
          <span className="sim">
            <i /> Simulation
          </span>
        </div>
      </header>
      <nav aria-label="Pilot screens">
        <div className="wrap tabbar">
          {tabs.map((tab) => (
            <a
              key={tab.id}
              href={"#" + tab.id}
              aria-current={tab.id === active ? "page" : undefined}
            >
              <span aria-hidden="true" className="nav-icon">
                {tab.icon}
              </span>
              {tab.label}
            </a>
          ))}
        </div>
      </nav>
      <main className="wrap" id="content" tabIndex={-1}>
        {children}
      </main>
      <footer>
        <div className="wrap foot">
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
