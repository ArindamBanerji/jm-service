import {
  Activity,
  BookOpen,
  ChartNoAxesColumnIncreasing,
  ChevronDown,
  GitFork,
  Layers3,
  LayoutDashboard,
  SlidersHorizontal,
} from "lucide-react";
import type { ReactNode } from "react";
import type { Enterprise, Mode } from "../api";
import { ModeBadge } from "./ModeBadge";

export const tabs = [
  { id: "dashboard", name: "Portfolio dashboard", icon: LayoutDashboard },
  { id: "scoring", name: "Live scoring", icon: SlidersHorizontal },
  {
    id: "discovery",
    name: "Factor discovery",
    icon: ChartNoAxesColumnIncreasing,
  },
  { id: "propagation", name: "Propagation", icon: GitFork },
  { id: "evidence", name: "Evidence FAQ", icon: BookOpen },
] as const;
export type Tab = typeof tabs[number]["id"];
export function TrmericShell({
  active,
  enterprise,
  enterprises,
  mode,
  onSelect,
  children,
}: {
  active: Tab;
  enterprise: string;
  enterprises: Enterprise[];
  mode: Mode;
  onSelect: (s: string) => void;
  children: ReactNode;
}) {
  return (
    <>
      <a
        href="#content"
        className="skip"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("content")?.focus();
        }}
      >
        Skip to content
      </a>
      <header className="mast">
        <div className="wrap mast-in">
          <a href="#dashboard" className="brand">
            <span className="brand-mark">
              <Layers3 size={23} />
            </span>
            Trmeric
          </a>
          <span className="product">Transformation intelligence</span>
          <div className="head-tools">
            <a className="source-link" title={mode === "live" ? "Use bundled replay" : "Connect to the live adapter"} href={"?mode=" + (mode === "live" ? "replay" : "live") + "#" + active}><ModeBadge mode={mode} /></a>
            <label className="pick">
              <span className="sr">Selected enterprise</span>
              <select
                value={enterprise}
                onChange={(e) => onSelect(e.target.value)}
              >
                {enterprises.map((e) => (
                  <option key={e.name}>{e.name}</option>
                ))}
              </select>
              <ChevronDown size={14} />
            </label>
          </div>
        </div>
      </header>
      <nav aria-label="Portfolio screens">
        <div className="wrap tab-list">
          {tabs.map(({ id, name, icon: Icon }) => (
            <a
              key={id}
              href={"#" + id}
              aria-current={active === id ? "page" : undefined}
            >
              <Icon size={16} />
              {name}
            </a>
          ))}
        </div>
      </nav>
      <main id="content" tabIndex={-1} className="wrap">
        {children}
      </main>
      <footer className="wrap">
        <span>
          <Activity size={15} /> JM decision intelligence
        </span>
        <span>Synthetic enterprise portfolio</span>
      </footer>
    </>
  );
}
