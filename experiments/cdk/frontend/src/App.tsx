import { useEffect, useState, useSyncExternalStore } from "react";
import { Layout, tabs, type TabId } from "./components/Layout";
import type { GroupMode } from "./components/DealerGroupToggle";
import { FleetScreen } from "./screens/FleetScreen";
import { TransferScreen } from "./screens/TransferScreen";
import { EvidenceScreen } from "./screens/EvidenceScreen";
import { FixedOpsScreen } from "./screens/FixedOpsScreen";
import { RecallScreen } from "./screens/RecallScreen";
import { LedgerScreen } from "./screens/LedgerScreen";

import { LiveScreen } from "./screens/LiveScreen";
import { GapScreen } from "./screens/GapScreen";

type Screen = TabId | "gap" | "live" | "CDK-08" | "CDK-09" | "CDK-10" | "CDK-11";
const directRoutes: Record<string, Screen> = {
  gap: "gap", live: "live", screen1: "fleet", screen3: "transfer", screen4: "evidence",
  fleet: "fleet",
  fixedops: "fixedops",
  "fixed-ops": "fixedops",
  evidence: "evidence",
  transfer: "transfer",
  recall: "recall",
  ledger: "ledger",
  "cdk-06": "fixedops",
  "cdk-08": "CDK-08",
  "cdk-09": "CDK-09",
  "cdk-10": "CDK-10",
  "cdk-11": "CDK-11",
};

function route(): Screen {
  const hash = location.hash.slice(1).toLowerCase();
  return Object.prototype.hasOwnProperty.call(directRoutes, hash) ? directRoutes[hash] : "fleet";
}

function activeTab(screen: Screen): TabId | null {
  if (screen === "CDK-08" || screen === "CDK-11") return "fixedops";
  if (screen === "CDK-09") return "recall";
  if (screen === "CDK-10") return "ledger";
  if (screen === "gap" || screen === "live") return null;
  return screen;
}

function subscribeToRoute(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

export function App() {
  const [groupMode, setGroupMode] = useState<GroupMode>("shared");
  const screen = useSyncExternalStore(subscribeToRoute, route, route);

  useEffect(() => {
    const selected = tabs.find((tab) => tab.id === activeTab(screen));
    document.title = `${selected?.label ?? (screen === "gap" ? "The Gap" : "Live Scoring")} · CDK Fixed Operations Intelligence`;
    window.scrollTo(0, 0);
  }, [screen]);

  let content;
  switch (screen) {
    case "gap": content = <GapScreen />; break;
    case "live": content = <LiveScreen />; break;
    case "CDK-09":
    case "CDK-10": content = <FixedOpsScreen scenarioId={screen} />; break;
    case "fleet":
      content = <FleetScreen mode={groupMode} onChange={setGroupMode} />;
      break;
    case "fixedops":
      content = <FixedOpsScreen scenarioId="CDK-06" />;
      break;
    case "CDK-08":
      content = <FixedOpsScreen scenarioId="CDK-08" />;
      break;
    case "CDK-11":
      content = <FixedOpsScreen scenarioId="CDK-11" />;
      break;
    case "evidence":
      content = <EvidenceScreen />;
      break;
    case "transfer":
      content = <TransferScreen />;
      break;
    case "recall":
      content = <>
        <div className="intro"><h1>Recall Response</h1><p>Local gates pause automation when evidence detects a recall drift.</p></div>
        <RecallScreen />
      </>;
      break;
    case "ledger":
      content = <LedgerScreen />;
      break;
  }

  return (
    <Layout active={activeTab(screen)}>
      <div key={screen}>{content}</div>
    </Layout>
  );
}
