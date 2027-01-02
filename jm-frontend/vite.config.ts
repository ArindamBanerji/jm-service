import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ''), ...process.env }
  const target = env.JM_API_PROXY_TARGET
  return {
    plugins: [react()],
    base: env.VITE_BASE_PATH || '/jm/brain/',
    server: {
      port: 5180,
      strictPort: true,
      proxy: target ? Object.fromEntries(
        ['/jm/v1', '/jm/brain/api', '/jm/register', '/jm/pricing/api', '/jm/docs', '/jm/openapi.json', '/docs/quickstart'].map(path => [path, { target, changeOrigin: true }]),
      ) : undefined,
    },
  }
})
