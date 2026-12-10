import { useEffect, useState } from "react";
import { Layout, tabs } from "./components/Layout";
import { FleetScreen } from "./screens/FleetScreen";
import { TransferScreen } from "./screens/TransferScreen";
import { EvidenceScreen } from "./screens/EvidenceScreen";

import { GapScreen } from "./screens/GapScreen";
import { LiveScreen } from "./screens/LiveScreen";

const pages = {
  gap: GapScreen,
  fleet: FleetScreen,
  live: LiveScreen,
  transfer: TransferScreen,
  evidence: EvidenceScreen,
};
const legacy: Record<string, keyof typeof pages> = {
  screen1: "fleet",
  screen3: "transfer",
  screen4: "evidence",
};
function route(): keyof typeof pages {
  const hash = location.hash.slice(1);
  return (
    tabs.find((tab) => tab.id === hash)?.id ??
    (Object.prototype.hasOwnProperty.call(legacy, hash) ? legacy[hash] : "gap")
  );
}
export function App() {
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
  const Page = pages[screen];
  return (
    <Layout active={screen}>
      <Page />
    </Layout>
  );
}
