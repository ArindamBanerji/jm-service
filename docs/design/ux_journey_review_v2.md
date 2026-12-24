# Enterprise Brain user journey review v2

24 December 2026 · JM-JOURNEY-REVIEW-V2

**Ready for an assisted paid pilot with a provisioned workspace. Hold self-service sales through the public funnel.** In the reviewed overhaul, a new user can register by email and reach a verified decision in one sitting. On the public product URL, a clean browser still showed **Connect your workspace**. Following Start Free led to the same key field. A buyer opening the public pricing dialog saw two plans with older limits. These are release blockers a prospect can reproduce before speaking to anyone. [Public product](https://dlj.dakshineshwari.net/jm/brain/) · [Start Free destination](https://dlj.dakshineshwari.net/jm/brain/#onboarding) · [Public plan dialog](https://dlj.dakshineshwari.net/jm/brain/#pricing)

## What was reviewed

The comparison grades the working tree at `7aeb6f7` **plus the UI changes**, using the [v1 rubric](ux_journey_review_v1.md). V1 already saw registration and the Spaces directory during its final reread. Giving either a second grade increase for appearing would overstate the change. P0 blocks public self-service, P1 affects a core task, and P2 affects clarity.

I read all 29 TypeScript and TSX files under `jm-frontend/src/`, the first 200 lines of both requested demo files, their entry controls, the landing-page cards, and the hosted catalog, gates and account handlers. **13 focused local Playwright tests passed.** The wizard test scored and verified against an isolated hosted service. The signup UI test supplied a registration response, and the pricing test supplied the actual Python catalog through a route fixture. The preceding overhaul session separately recorded Free signup through verification against a fresh local database. The public browser checks in this review used a clean session and read-only requests. Authenticated production screens, email delivery and payment completion remain unverified. [Wizard test](../../jm-frontend/tests/onboarding.spec.ts#L78) · [Visitor tests](../../jm-frontend/tests/welcome.spec.ts#L12) · [Overhaul verification](../session_state.md)

## Grade comparison

| Stage | V1 | V2 overhaul | Change | Priority | What decides the grade |
|---|:---:|:---:|:---:|---|---|
| Discovery | B | B | = | P1 local · P0 public | The local welcome offers a choice, but the demo link lands on marketing. The public root still asks only for a key. |
| Registration | C | C | = | P1 local · P0 public | First signup works locally. A returning owner with a lost key has no recovery action. Public Start Free cannot collect an email. |
| Onboarding | B | B | = | P1 | Templates and guided scoring work in one sitting. Reload loses the wizard’s place. |
| First value | C | C | = | P1 | A real verdict appears. The explanation is identical whether learning occurred or not. |
| Daily use | B | B | = | P1 | The early-use card works at the right boundary. Assigning the morning review queue still takes investigation. |
| Expert workflow | B | B | = | P1 | Sorting and correction work. “Agree” can record execution before the expert knows the outcome. |
| Scaling | C | C | = | P1 | The directory and transfers are usable. A first chain needs the API. |
| Administration | C | B | ↑ | P1 local · P0 public | The local five-plan comparison now uses billing data. Public purchase terms still disagree. |

### 1. Discovery · B (=)

**Works now.** Locally, a visitor without a key sees a dark-green Enterprise Brain hero, a tenant-key form, a free-registration link, a demo link and a quickstart link. A developer can recognize the key, the 10,000-decision allowance and the path to integration. A VP of Operations can identify the product and the free offer, but “programmable software asset” gives them little basis for choosing a first workflow. The landing page’s claims-adjuster example makes that choice easier. [Welcome component, lines 163–184](../../jm-frontend/src/components/shared/ApiProvider.tsx#L163) · [Landing example, line 313](../../experiments/je-demo/brain.html#L313)

**Still broken.** “Try the interactive demo” opens the same marketing page that offers Start Free. The local regression test checks the href alone. The standalone Live Demo and Three Layers demo are separate experiences. At review time the public `expert.html` returned 200 and offered a demo-key field, while the sibling `brain_demo.html` URL returned 404. On the public product root, both personas encountered the bare key form. The overhaul’s exact quickstart target also returned 404 publicly, while its `.html` destination returned 200. **P1** for the misleading demo link, **P0** for the deployed entry screen. [KeyPrompt, lines 179–181](../../jm-frontend/src/components/shared/ApiProvider.tsx#L179) · [Demo-link test, line 36](../../jm-frontend/tests/welcome.spec.ts#L36) · [Live Demo setup](../../experiments/je-demo/brain_demo.html#L339) · [Three Layers setup](../../experiments/je-demo/expert.html#L241) · [Working quickstart](https://dlj.dakshineshwari.net/docs/quickstart.html)

### 2. Registration · C (=)

**Works now.** The local form asks only for email. It posts to the public signup handler, saves the returned owner key and opens onboarding. The wizard shows a masked key and lets the owner copy the full value. That transition confirms success implicitly. [RegistrationForm, lines 194–221](../../jm-frontend/src/components/shared/ApiProvider.tsx#L194) · [CurrentKey, line 30](../../jm-frontend/src/pages/adminShared.tsx#L30) · [Wizard welcome, line 85](../../jm-frontend/src/pages/OnboardingPage.tsx#L85)

**Still broken.** An already-registered user gets a message to connect with their existing key. On a new device, an owner who lost that key reaches a dead end. Mailbox recovery and token confirmation exist in the hosted API, but neither public form links to them. The success screen also lacks an explicit “Account created — save your owner key” confirmation. **P1** locally. **P0** publicly, where the onboarding route still rendered the key prompt. [Duplicate-email branch, line 203](../../jm-frontend/src/components/shared/ApiProvider.tsx#L203) · [Public route guard, line 83](../../jm-frontend/src/components/Shell.tsx#L83) · [Recovery request](../../hosted/jm_hosted/routers/auth.py#L74) · [Recovery confirmation](../../hosted/jm_hosted/routers/auth.py#L99)

### 3. Onboarding · B (=)

**Works now.** The five-step wizard explains a decision space before setup. All four domain templates and Custom have a one-line description that changes with the selection. The first score is guided through named factor sliders, a recommendation, confidence, ranked distances and a verification action. [Template descriptions, line 16](../../jm-frontend/src/pages/OnboardingPage.tsx#L16) · [Template picker through first score, lines 93–109](../../jm-frontend/src/pages/OnboardingPage.tsx#L93)

**Still broken · P1.** Step, space ID, draft values and receipt live in component state. Reload after creation returns the user to Welcome while the space still occupies the Free allowance. The wizard sends the fixed oracle policy `team_review_v1` without explaining who qualifies to verify an outcome. It also chooses the first category and starts every factor at 0.50. A claims adjuster can operate the sliders without knowing how to encode an actual claim. [Wizard state, lines 40–47](../../jm-frontend/src/pages/OnboardingPage.tsx#L40) · [Create and score, lines 58–66](../../jm-frontend/src/pages/OnboardingPage.tsx#L58)

### 4. First value · C (=)

**Works now.** The operator can verify the observed action against the original receipt and see the verdict. The Dashboard explains open and closed gates. The space’s Gate tab shows category-level signal, threshold and progress toward the verification floor. [Verification request, lines 68–73](../../jm-frontend/src/pages/OnboardingPage.tsx#L68) · [Gate description, lines 71–78](../../jm-frontend/src/pages/DashboardPage.tsx#L71) · [Category gate evidence, lines 211–226](../../jm-frontend/src/pages/SpaceDetailPage.tsx#L211)

**Still broken · P1.** The observed action defaults to the recommendation. Both `Learned: true` and `Learned: false` receive “This verification teaches the system.” The operator knows verification returned a verdict, but cannot tell from the explanation whether scoring changed, why an update was withheld, or where to inspect this category’s evidence. Give a recorded-only outcome its own message and link to the relevant gate. Show a reason only when the service supplies one. [Default action, line 66](../../jm-frontend/src/pages/OnboardingPage.tsx#L66) · [Result copy, lines 110–115](../../jm-frontend/src/pages/OnboardingPage.tsx#L110)

### 5. Daily use · B (=)

**Works now.** A workspace with spaces and fewer than ten lifetime decisions gets “What next” with quickstart and API links. The boundary test showed the card at nine and its removal at ten. With zero spaces, the primary action is Create space. Accuracy, gate status and conservation have title tooltips. A lead can follow cohort alerts and use entity or drift summaries on eligible tiers to find a space with a measured problem. [Guidance and empty state, lines 263–304](../../jm-frontend/src/pages/DashboardPage.tsx#L263) · [Metric tooltips, lines 58–78](../../jm-frontend/src/pages/DashboardPage.tsx#L58) · [Boundary test, line 25](../../jm-frontend/tests/welcome.spec.ts#L25)

**Still broken · P1.** The space cards give total and verified counts, but no pending-review count or direct queue action. The Expert Panel picker lists names. A lead trying to assign today’s work must open spaces individually. The meter under multiple category badges represents only the first category, and a cohort “View all” link opens one space. Label both destinations explicitly. [Space card, lines 48–78](../../jm-frontend/src/pages/DashboardPage.tsx#L48) · [Cohort link, line 118](../../jm-frontend/src/pages/DashboardPage.tsx#L118) · [Expert space picker, line 517](../../jm-frontend/src/pages/ExpertPanelPage.tsx#L517)

### 6. Expert workflow · B (=)

**Works now.** Space Detail links directly to its Expert Panel. An empty queue explains that scoring through the API supplies decisions for review and links to the docs. The queue defaults to issuance uncertainty, with newest available. The server orders measured uncertainty descending and puts unmeasured receipts last. The correction drawer collects another action and an optional reason, and reports whether the correction was applied. Local browser checks covered the empty state, changing sort order and submitting a correction. [Space header, line 391](../../jm-frontend/src/pages/SpaceDetailPage.tsx#L391) · [Queue sort, line 243](../../jm-frontend/src/pages/ExpertPanelPage.tsx#L243) · [Empty state, line 409](../../jm-frontend/src/pages/ExpertPanelPage.tsx#L409) · [Backend ordering, line 155](../../hosted/jm_hosted/routers/uncertainty.py#L155)

**Still broken · P1.** “Agree” submits the recommendation as the executed action with the current observation time. Agreement with a proposed decision and knowledge that it actually happened are different judgments. The primary queue lacks an explicit “Awaiting outcome” action before submission. Correct is disabled when factors are absent without telling the reviewer why. [Card controls, lines 212–222](../../jm-frontend/src/pages/ExpertPanelPage.tsx#L212) · [Feedback and verification branches, lines 279–317](../../jm-frontend/src/pages/ExpertPanelPage.tsx#L279)

### 7. Scaling · C (=)

**Works now.** Spaces is a real directory. Each named row links to the space and shows decisions, verified count, accuracy, category gate status and creation date. Eligible teams can inspect existing chain mappings and propagation history. Transfers has a visible tab, donor readiness, recipient selection, compatibility preview, overwrite consent and an apply action. [Space rows, lines 7–32](../../jm-frontend/src/pages/SpaceListPage.tsx#L7) · [Chain detail, line 235](../../jm-frontend/src/pages/SpaceDetailPage.tsx#L235) · [Transfer preview, line 375](../../jm-frontend/src/pages/SpaceActions.tsx#L375)

**Still broken · P1.** A Starter owner with two unlinked spaces has no first-chain action in the product UI. The Chains tab appears for an existing connection or an explicit fragment and only reads connections and history. Creating a chain requires the API. Transfer is a different operation and does not establish a chain. With only one space, New Transfer is disabled without explaining the need for a recipient. [Tab conditions, lines 359–373](../../jm-frontend/src/pages/SpaceDetailPage.tsx#L359) · [Transfer prerequisites, line 285](../../jm-frontend/src/pages/SpaceActions.tsx#L285) · [Chain creation endpoint](../../hosted/jm_hosted/routers/chains.py#L130)

### 8. Administration · B (↑ from C)

**Works now.** The local dialog reads all five tiers from the hosted catalog, including prices, decisions, spaces and feature descriptions. The catalog derives numeric allowances from billing. Eligible owners see Rotate API Key with confirmation and a 24-hour grace period, usage, invoices and cancellation controls. The frontend sales address is `banerji.arindam@gmail.com`; the obsolete address was absent from the reviewed frontend source. [Dialog and contact, lines 113–119](../../jm-frontend/src/components/shared/ApiProvider.tsx#L113) · [Catalog rendering, lines 142–158](../../jm-frontend/src/components/shared/ApiProvider.tsx#L142) · [Settings, lines 154–173](../../jm-frontend/src/pages/SettingsPage.tsx#L154) · [Billing, lines 43–78](../../jm-frontend/src/pages/BillingPage.tsx#L43)

**Still broken.** An owner with zero spaces gets redirected away from Settings, so cannot rotate a key there before setup. **P1.** The public dialog still showed only Starter and Pro. The unauthenticated public pricing API returned 401; deploying the new frontend alone would cause its catalog request to fail. **P0** for the joint frontend/API release. [Empty-tenant route guard, line 90](../../jm-frontend/src/components/Shell.tsx#L90) · [Catalog error handling, line 153](../../jm-frontend/src/components/shared/ApiProvider.tsx#L153) · [Expected public API access, line 44](../../hosted/jm_hosted/auth.py#L44) · [Public catalog URL](https://dlj.dakshineshwari.net/jm/pricing/api)

## LP-18 and the product promise

**Prices, decisions and spaces agree in the reviewed landing source and local dialog. They disagree on the public sites.** The local landing cards remain hand-authored, so a catalog change still needs a landing-page check. [Public landing page](https://abanerji-rgi-demo.static.hf.space/brain.html#pricing) · [Landing source, lines 398–422](../../experiments/je-demo/brain.html#L398) · [Billing limits, lines 26–31](../../hosted/jm_hosted/billing/tiers.py#L26) · [Catalog builder, lines 48–66](../../hosted/jm_hosted/routers/pricing.py#L48)

| Plan | Local LP and dialog · monthly price / decisions / spaces | Public observation on 24 December |
|---|---|---|
| Free | $0 / 10,000 / 1 | Landing agrees. Public dialog omits Free. |
| Starter | $49 / 50,000 / 5 · chaining | Landing says 3 spaces. Public dialog says 100,000 decisions, 10 spaces and Entity Memory. |
| Pro | $149 / 200,000 / 15 · Entity Memory and expert review | Landing says 10 spaces, 25 scans and drift. Public dialog says 500,000 decisions, 25 spaces and drift. |
| Business | $399 / 500,000 / 25 · drift, scavenging, GLVQ and webhooks | Landing lists Business. Public dialog omits it. |
| Enterprise | Custom / unlimited / unlimited · SSO and on-prem | Landing lists Enterprise. Public dialog omits it. |

**One purchase question survives deployment.** The local landing advertises 5 Starter and 100 Pro scans per month. Those are catalog allowances, but the expertise scan endpoint requires the Business scavenging feature. The product dialog omits scan counts. The landing also advertises email/priority support and audit-log or SLA terms beyond the dialog’s descriptions. Before selling scans, specify which scan operation each tier can actually invoke. Paid “Get Started” links on the landing open email, whereas the product offers checkout. Label that handoff as a sales inquiry. [Landing, lines 404–422](../../experiments/je-demo/brain.html#L404) · [Feature gate, lines 13–17](../../hosted/jm_hosted/billing/feature_gate.py#L13) · [Scan router, line 39](../../hosted/jm_hosted/routers/expertise_scan.py#L39)

| Landing promise | What a customer can operate in the reviewed product |
|---|---|
| Score, verify, learn, conservation gate and transfer | The wizard and Gate tab demonstrate the first four. Eligible donors can transfer to another space after preview. A single verification does not demonstrate that learning occurred. [Wizard result](../../jm-frontend/src/pages/OnboardingPage.tsx#L113) · [Transfer apply](../../jm-frontend/src/pages/SpaceActions.tsx#L245) |
| Entity Memory, drift, cohort monitoring and expert review | Eligible accounts have entity detail and quality history, rolling accuracy and PSI, cohort alerts, and an uncertainty-first queue. These are usable screens. [Entity detail](../../jm-frontend/src/pages/EntityMemoryPanel.tsx#L47) · [Drift](../../jm-frontend/src/pages/DriftPanel.tsx#L39) · [Cohorts](../../jm-frontend/src/pages/DashboardPage.tsx#L117) |
| Historical evidence extraction | Business Scavenging exposes demand, dry scans, candidates and hint review. Running a scan requires an enabled policy and an approved source envelope in JSON. A business owner arriving with a file lacks a guided import. [Scan controls, lines 214–246](../../jm-frontend/src/pages/ExpertiseWorkspace.tsx#L214) |
| Cross-space propagation and effective-dated policies | Existing mappings, events and dates are inspectable. The workspace has no first-chain or policy-authoring flow. A demo control is not evidence of a product control. [Space overview](../../jm-frontend/src/pages/SpaceDetailPage.tsx#L93) · [Space tabs](../../jm-frontend/src/pages/SpaceDetailPage.tsx#L364) |
| GLVQ auto-switch, SSO, audit log, on-prem and dedicated service | Plan and sales copy describe these capabilities. The reviewed navigation provides no GLVQ activation view, SSO setup or tenant-wide audit browser. On-prem deployment, support and SLAs require a delivery conversation. CPU and latency claims also require separate performance evidence. [Landing capabilities](../../experiments/je-demo/brain.html#L212) · [Enterprise card](../../experiments/je-demo/brain.html#L419) · [Workspace routes](../../jm-frontend/src/App.tsx#L22) |

## Paying-customer decision

**Release check.** From a fresh public browser, follow Start Free to email signup, open the quickstart, follow the demo CTA to a working demonstration, and compare the five public plans with the deployed catalog. Then have an owner resume setup after a reload and an expert explain whether a recorded verification changed scoring. The first set establishes that prospects receive the reviewed release. The second establishes that a team can use it independently.

**What I would tell a prospect today:** “Bring one recurring decision and one case whose outcome you already know. We can walk through scoring it, recording what happened, and reading the evidence gate in a provisioned workspace. The developer quickstart is public. For a hands-on evaluation, contact us for access and confirm the plan for your workflow before buying.” [Developer quickstart](https://dlj.dakshineshwari.net/docs/quickstart.html) · [Product contact](mailto:banerji.arindam@gmail.com)
