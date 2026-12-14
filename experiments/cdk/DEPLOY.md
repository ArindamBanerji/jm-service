# CDK Fixed Operations demo deployment

The production bundle is replay-first and self-contained. It is ready to copy
under the `/cdk/` path of the `rgi-site` Cloudflare Pages project.

```powershell
cd experiments/cdk/frontend
npm ci
npm run build
Copy-Item -Recurse -Force dist\* "$env:CLAUDE_RGI\cdk\"
Set-Location $env:CLAUDE_RGI
npx wrangler pages deploy src --project-name rgi
```

The build uses Vite `base: "/cdk/"`; do not serve the bundle at the site
root. Verify `https://rgi.dakshineshwari.net/cdk/` after deployment:

1. The five fixed-operations routes (`#cdk-06` through `#cdk-11`) render, including transfer intelligence, economics and recall/drift evidence on their Fleet, Evidence and Recall screens.
2. Each evidence drill-down opens and shows its manifest hash.
3. The legacy Gap, Rooftops, Live, Transfer and Evidence routes remain usable. Fleet reads CDK-R03 transfer checkpoints, Evidence reads CDK-R04 monthly economics, and Recall Response reads CDK-09/R05 drift checkpoints.
4. Dark mode and a 400px viewport have no blank panels or horizontal overflow.

The checked-in `frontend/deployment_manifest.json` records the qualified file
list, SHA-256 hashes, total size, `/cdk/` base path and D01–D06 build range.
The live adapter is optional; replay mode makes no JM API request.

