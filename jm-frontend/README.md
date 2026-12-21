# Enterprise Brain

Run `npm ci` and set `JM_API_PROXY_TARGET` in `.env.local` to the origin of the combined Railway service. Run `npm run dev` and open `/jm/brain/` on port 5180. Enter a tenant API key when prompted.

Production uses the same origin for the API and docs. The service Dockerfile builds the shell and the combined app serves it at `/jm/brain/`, including deep links. For an alternative static host, set `VITE_BASE_PATH` before building, configure navigation fallback, and route `/jm/v1` and the JM docs to the API.

Run `npm run build`, `npx tsc --noEmit`, and `npm test`. Playwright uses Chromium and a dedicated local test server with fixture API responses.
