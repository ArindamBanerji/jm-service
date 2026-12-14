# CDK Fixed Operations demo deployment

The production bundle is replay-first and self-contained. It is ready to copy
under the `/cdk/` path of the `rgi-site` Cloudflare Pages project.

```powershell
cd experiments/cdk/frontend
npm ci
npm run build
New-Item -ItemType Directory -Force "$env:CLAUDE_RGI\src\cdk" | Out-Null
Copy-Item -Recurse -Force dist\* "$env:CLAUDE_RGI\src\cdk\"
Set-Location $env:CLAUDE_RGI
npx wrangler pages deploy src --project-name rgi
```

The build uses Vite `base: "/cdk/"`; do not serve the bundle at the site
root.

The six top-level screens appear in this order: Fleet Overview, Fixed Ops,
Evidence, Transfer, Recall and Ledger. The landing screen is Fleet Overview.
Each screen uses bundled replay evidence from `fixed_ops.json` and the other
checked-in static data files. The live adapter is outside the six-screen
navigation flow.

Verify `https://rgi.dakshineshwari.net/cdk/` after deployment:

1. Each of the six navigation tabs opens its screen and hash deep links work.
2. Arrow keys change the active desktop tab. Below 500px, the screen selector
   exposes all six destinations.
3. The header shows the demo name, Judgment Memory subtitle, rooftops and
   version from the build metadata.
4. Light and dark system themes render with the shared CSS color variables.
5. Fleet transfer, fixed-operations scenarios, recall drift evidence and the
   three-month ledger render from replay data without external requests.
6. All assets resolve below `/cdk/`, and the deployment root contains
   `index.html` and `assets/` from the built `dist/` directory.

The checked-in `frontend/deployment_manifest.json` records the qualified file
list, SHA-256 hashes, total size, `/cdk/` base path and build version and timestamp.
Series downloads include the original experiment data compressed with gzip.
The live adapter is optional; replay mode makes no JM API request.

