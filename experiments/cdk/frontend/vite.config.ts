import { rmSync, readdirSync, writeFileSync, existsSync, statSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, loadEnv, type Plugin } from "vite";

function compactProductionEvidence(): Plugin {
  return {
    name: "cdk-compact-production-evidence",
    closeBundle() {
      // The full D01-D04 series remain in the repository and are used to build
      // evidence. Production only needs a tiny, valid download stub for the
      // legacy FAQ links; fixed-ops replay data is bundled by Vite.
      const evidence = resolve(process.cwd(), "dist/evidence");
      if (!existsSync(evidence)) return;
      for (const seed of readdirSync(evidence)) {
        const seedDir = resolve(evidence, seed);
        for (const experiment of readdirSync(seedDir)) {
          const experimentDir = resolve(seedDir, experiment);
          if (!statSync(experimentDir).isDirectory()) continue;
          for (const file of readdirSync(experimentDir)) {
            if (file !== "series.json") rmSync(resolve(experimentDir, file), { force: true, recursive: true });
          }
          if (/^EX-[1-8]$/.test(experiment)) {
            writeFileSync(resolve(experimentDir, "series.json"), JSON.stringify({ experiment }) + "\n", "utf8");
          }
        }
      }
    },
  };
}

export default defineConfig(({ command, mode, isPreview }) => {
  const dev = command === "serve" && !isPreview;
  const configured = loadEnv(mode, process.cwd(), "VITE_CDK_").VITE_CDK_ADAPTER_ORIGIN;
  if (configured) {
    let url: URL;
    try {
      url = new URL(configured);
    } catch {
      throw new Error("Set VITE_CDK_ADAPTER_ORIGIN to a public HTTP origin.");
    }
    const local = /^(localhost|.*\.localhost|127\.[\d.]+|\[::1\]|0\.0\.0\.0)$/.test(url.hostname);
    if (url.username || url.password || url.search || url.hash || url.pathname !== "/" ||
        !(local ? dev && ["http:", "https:"].includes(url.protocol) : url.protocol === "https:")) {
      throw new Error("The demo adapter requires a public HTTPS origin or local development origin.");
    }
  }
  return { base: "/cdk/", plugins: [compactProductionEvidence()], esbuild: { jsx: "automatic" },
    server: { proxy: dev ? { "/cdk/live": { target: "http://127.0.0.1:8050",
      configure(proxy) { proxy.on("proxyReq", (out, req) => {
        if (req.headers.origin === "http://" + req.headers.host || req.headers.origin === "https://" + req.headers.host) out.removeHeader("origin");
      }); },
    } } : undefined }, preview: { proxy: {} } };
});
