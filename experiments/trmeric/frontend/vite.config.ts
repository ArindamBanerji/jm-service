import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ command, mode, isPreview }) => {
  const dev = command === "serve" && !isPreview;
  const base = loadEnv(mode, process.cwd(), "VITE_TRMERIC_").VITE_TRMERIC_API_BASE;
  if (base) {
    const origin = "https://demo.invalid";
    const url = new URL(base, origin);
    const relative = base.startsWith("/") && !base.startsWith("//") && url.origin === origin;
    const local = /^(localhost|.*\.localhost|127\.[\d.]+|\[::1\]|0\.0\.0\.0)$/.test(url.hostname);
    const remote = /^https?:\/\//.test(base) && (local ? dev : url.protocol === "https:");
    if ((!relative && !remote) || url.username || url.password || url.search || url.hash || base.includes("\\"))
      throw new Error("VITE_TRMERIC_API_BASE requires a same-origin path or public HTTPS API base.");
  }
  return {
    base: "/trmeric/",
    build: { rollupOptions: { output: { manualChunks(id: string) {
      if (id.includes("commonjsHelpers") || /\/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react-runtime";
      if (id.includes("/node_modules/recharts/")) return "charts";
    } } } },
    esbuild: { jsx: "automatic" },
    server: { port: 5178, strictPort: true, proxy: dev ? { "/trmeric/api": "http://127.0.0.1:8040" } : undefined },
    preview: { proxy: {} },
  };
});
