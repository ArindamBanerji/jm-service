import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const configured = loadEnv(mode, process.cwd(), "VITE_CDK_").VITE_CDK_ADAPTER_ORIGIN;
  if (configured) {
    let url: URL;
    try {
      url = new URL(configured);
    } catch {
      throw new Error("Set VITE_CDK_ADAPTER_ORIGIN to a public HTTP origin.");
    }
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
    if (url.username || url.password || url.search || url.hash || url.pathname !== "/" ||
        !(url.protocol === "https:" || (local && url.protocol === "http:"))) {
      throw new Error("The demo adapter requires a public HTTPS origin or local development origin.");
    }
  }
  return { base: "/cdk/", esbuild: { jsx: "automatic" } };
});
