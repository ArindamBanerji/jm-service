import { useEffect, useState } from "react";
import { Layout, tabs } from "./components/Layout";
import type { GroupMode } from "./components/DealerGroupToggle";
import { FleetScreen } from "./screens/FleetScreen";
import { TransferScreen } from "./screens/TransferScreen";
import { EvidenceScreen } from "./screens/EvidenceScreen";
import { GapScreen } from "./screens/GapScreen";
import { LiveScreen } from "./screens/LiveScreen";
import { FixedOpsScreen } from "./screens/FixedOpsScreen";

const pages = {
  gap: GapScreen,
  live: LiveScreen,
  transfer: TransferScreen,
  evidence: EvidenceScreen,
};
type Screen = keyof typeof pages | "fleet" | "CDK-06" | "CDK-08" | "CDK-09" | "CDK-10" | "CDK-11";
const legacy: Record<string, Screen> = {
  screen1: "fleet",
  screen3: "transfer",
  screen4: "evidence",
};
function route(): Screen {
  const hash = location.hash.slice(1);
  const fixed = hash.toUpperCase();
  if (["CDK-06", "CDK-08", "CDK-09", "CDK-10", "CDK-11"].includes(fixed)) return fixed as Screen;
  return (
    tabs.find((tab) => tab.id === hash)?.id ??
    (Object.prototype.hasOwnProperty.call(legacy, hash) ? legacy[hash] : "gap")
  );
}
export function App() {
  const [groupMode, setGroupMode] = useState<GroupMode>("shared");
  const [screen, setScreen] = useState(route);
  useEffect(() => {
    function change() {
      const id = route();
      if (location.hash !== "#" + id) history.replaceState(null, "", "#" + id);
      setScreen(id);
    }
    change();
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    document.title =
      tabs.find((tab) => tab.id === screen)?.label + " · CDK Dealer Fleet";
    window.scrollTo(0, 0);
  }, [screen]);
  const Page = screen === "fleet" || screen.startsWith("CDK-") ? null : pages[screen as keyof typeof pages];
  return (
    <Layout active={screen}>
      {Page ? (
        <Page />
      ) : (
        screen === "fleet" ? <FleetScreen mode={groupMode} onChange={setGroupMode} /> : <FixedOpsScreen scenarioId={screen} />
      )}
    </Layout>
  );
}
