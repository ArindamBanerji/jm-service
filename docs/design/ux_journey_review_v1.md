# Enterprise Brain user journey review

24 December 2026 · JM-UX-REVIEW · Product decision

**Release verdict. Suitable for an assisted paid pilot. Hold broad self-service sales until the advertised tiers match checkout.** A new visitor can register, create a space, score and verify. The primary breaks come when a returning owner has lost their key, a reviewer has to interpret “Learned: false,” or a Pro buyer discovers that the advertised drift feature requires Business.

### Scope and grades

This review traced all 29 TypeScript and TSX files under `jm-frontend/src/`, the linked routes, four stylesheets, both public entry points, the hosted registration handler and plan catalog. Visual observations use the saved desktop Dashboard and Expert Panel and mobile Onboarding and Settings captures in `jm-frontend/artifacts/v39-screenshots/`. Concurrent frontend changes added public registration and a Spaces directory during inspection. The grades reflect the reread working tree. These are source and saved-screen observations. Live registration, payment, production availability and measured user behavior are outside the evidence. Frontend references below start at `jm-frontend/src/` unless another root is given.

A means independently usable throughout, B means the main task works with localized friction, C requires interpretation or a workaround, D requires substantial assistance, and F means the intended user cannot complete the step in the product UI. P0 blocks self-service release, P1 affects core work or purchase confidence, and P2 improves clarity or safety once the path works.

| Stage | Grade | Highest priority | Deciding observation |
|---|---|---|---|
| Discovery | B | P2 | New and returning visitors have separate entry paths. The welcome copy offers little operational context. |
| Registration | C | P1 | Email signup connects a new workspace, but an existing owner who lost their key has no recovery action. |
| Onboarding | B | P1 | A keyed user can score a real case using a domain template in one sitting. |
| First value | C | P1 | A verified receipt returns a learning flag, but the explanation stays the same for both outcomes. |
| Daily use | B | P1 | Monitoring works. Finding the next case to review takes a separate search by space. |
| Expert workflow | B | P1 | The queue supports meaningful review, but agreement can be mistaken for verified real-world execution. |
| Scaling | C | P1 | Transfers are actionable. The directory works, but the first chain has no setup action. |
| Administration | C | P0 | Owners have billing and key controls, but buyers encounter incompatible entitlements. |

### 1. Discovery · B · P2

**What works.** The RGI “Product Page” link opens `/jm/brain/` in a new tab. The Enterprise Brain “Start Free” link goes to `/jm/brain/#onboarding`. The router translates that fragment into the wizard and retains the query string. A returning visitor with a saved key can resume the intended route. See sibling repo `../rgi-site/index.html:212`, `experiments/je-demo/brain.html:143`, `App.tsx:16–31` and `components/shared/ApiProvider.tsx:17–26`.

**Where the visitor gets stuck.** Product Page and direct visitors see a standalone welcome with existing-key, free registration, demo and quickstart choices. Start Free goes straight to email registration. The tagline describes a “persistent, programmable software asset” before the visitor sees what a reviewer actually does. The demo and docs offer a way to investigate, though an operations buyer must choose among three equally styled links. See `components/Shell.tsx:82–84` and `components/shared/ApiProvider.tsx:133–155`.

**Recommended fix.** Use one operational example above the choices, such as an invoice routed to review and later verified. Make “Create free workspace” the primary new-visitor action and retain the existing key and demo paths.

### 2. Registration · C · P1

**What works.** Start Free shows an email field, the free allowance and Create free account. Registration posts to `/jm/register` on the default combined mount, stores the returned owner key and opens the wizard, whose welcome screen supports copying the key. Invalid email, duplicate registration, rate limits and request failure have feedback. See `components/shared/ApiProvider.tsx:160–193`, `combined_app.py:181`, `hosted/jm_hosted/routers/register.py:83–95` and `pages/OnboardingPage.tsx:83–86`.

**Where the visitor gets stuck.** A 409 tells the owner to connect with their key. The link goes back to the existing-key prompt. Someone on a new device who lost the key has no recovery path on either screen, and the welcome email contains only a masked key. A 429 says to try later without a retry time. See `components/shared/ApiProvider.tsx:141–152,174–192` and `hosted/jm_hosted/routers/register.py:92`.

**Recommended fix.** Explain that the first key should be saved. Offer “Recover my workspace” on both forms and carry the submitted email into recovery after a 409. Surface the retry interval when available. The hosted mailbox flow already has request and confirmation handlers at `hosted/jm_hosted/routers/auth.py:74,99`.

### 3. Onboarding · B · P1

**What works.** The empty dashboard links to a five-step wizard. Insurance, invoice, security and field-service templates supply concrete categories, actions and factors. Custom setup explains its minimums and lets users edit chips. Once a named space exists, scoring returns a recommendation, confidence, ranked distances and a route to verification. Back and Skip let a user continue in the same visit. See `pages/DashboardPage.tsx:289–295` and `pages/OnboardingPage.tsx:8–35,76–109,116–124`.

**Where the operator gets stuck.** Template axes are read-only, scoring always uses the first category and every factor starts at 0.50. An adjuster has no guidance for translating claim amount into a 0–1 input. Space creation persists immediately, but step, space ID and receipt live in component state. Returning after a reload starts at Welcome, even if the free tenant has already used its space. Errors surface a generic request status. The Decisions empty state points to an Expert Panel whose main action requires existing receipts. See `pages/OnboardingPage.tsx:39–66,93–106`, `pages/Decisions.tsx:169–175` and `pages/ExpertPanelPage.tsx:394–409`.

**Recommended fix.** Add a named example case with labeled low/high factor anchors, editable template defaults and a category picker. Resume setup against the created space and receipt. Put “Score a decision” on the space’s empty Decisions tab. Recovery should return a user who reloads after creation to that same space without consuming another allowance.

### 4. First value · C · P1

**What works.** The wizard links score and verification with a receipt and reuses an evidence identifier on retry. The user can select what actually happened and see the verdict and `learned` flag. The separate Gate tab already shows category-specific evidence, signal, threshold and count remaining to the verification floor. See `pages/OnboardingPage.tsx:63–73,105–115` and `pages/SpaceDetailPage.tsx:194–226`.

**Where the operator gets stuck.** The executed action defaults to the recommendation. After either learning result, the success copy says “This verification teaches the system.” A user who sees `Learned: false` cannot tell whether the outcome was recorded successfully, whether more evidence is needed or what to verify next. Finish and Skip can lead to the same setup-complete heading. See `pages/OnboardingPage.tsx:51,66,110–124`.

**Recommended fix.** Require an explicit observed action. Show the receipt, verdict and learning effect as separate facts. For a closed gate, show the category’s actual evidence and a link to its gate and next review. For an applied update, name the affected category. If the service supplies no reason, say that the cause is unavailable and link to the receipt. A skipped verification should leave a resumable “Verify your first outcome” task.

### 5. Daily use · B · P1

**What works.** A lead can inspect monthly usage, decision and verification counts, accuracy with a seven-day direction, category gate badges and recent activity. Eligible plans add chain, cohort, entity and drift summaries. Alerts link to their space. Individual panels offer retry, and limited ledger access falls back to recent decisions. See `pages/DashboardPage.tsx:26–80,145–157,222–235,259–333` and `components/TopBar.tsx:72–82`.

**Where the lead gets stuck.** The dashboard answers “What happened?” better than “Who needs a review today?” It shows no pending review workload per space. Opening Expert Panel from the dashboard brings up a space picker with names alone. “View all” on the cross-space cohort summary opens one space, and the gate meter below a card’s category badges represents only the first category. See `pages/DashboardPage.tsx:69–78,106–133` and `pages/ExpertPanelPage.tsx:504–520`.

**Recommended fix.** Give each card a pending count linked directly to its queue. Identify the category beside its meter. Label the cohort link with the destination space or provide an all-space alert list. When a count fails to load, keep the review link and distinguish unavailable data from a verified zero.

### 6. Expert workflow · B · P1

**What works.** After selecting a space, the expert sees a ten-item queue ordered by uncertainty, with newest as an alternative. Receipt cards show the recommended action, confidence and factors. The correction drawer shows the full factors and accepts a different action plus an optional reason. The workflow handles concurrent reviews, reports an observation awaiting a final outcome and refreshes personal correction history and impact. See `pages/ExpertPanelPage.tsx:117–155,185–222,242–248,271–340,369–425,459–483` and `pages/ExpertImpact.tsx:24–50,228–261`.

**Where the expert gets stuck.** “Agree” submits the recommendation as the executed action using the current time. A reviewer may agree with a recommendation before knowing what happened. Correct is silently disabled for a receipt without factors. The separate hint-review flow has a defer action, but the primary queue gives this reviewer no explicit “Outcome unknown” action. Impact labels `changed / submitted` as “Acceptance rate,” which sounds like a human approval metric. See `pages/ExpertPanelPage.tsx:212–222,295–317`, `pages/ExpertiseWorkspace.tsx:125–132` and `pages/ExpertImpact.tsx:232–245`.

**Recommended fix.** Label the action “Confirm observed outcome,” show the action being confirmed, and offer “Awaiting outcome” without submitting evidence. Explain missing-factor restrictions on the card. Rename the impact metric “Corrections that changed scoring.” Keep receipt-level application feedback next to the reviewed card so experts can distinguish saved evidence from applied learning.

### 7. Scaling · C · P1

**What works.** The dashboard creates additional spaces, the sidebar expands to named spaces, and eligible users can inspect connected spaces, factor mappings and propagation receipts. The transfer flow has donor readiness, recipient selection, compatibility warnings, overwrite consent and history. See `components/Shell.tsx:40–47`, `pages/DashboardPage.tsx:302–316`, `pages/SpaceDetailPage.tsx:234–307` and `pages/SpaceActions.tsx:224–259,280–315,348–413`.

**Where the owner gets stuck.** Spaces now has a directory with metrics, retry and Create space. At 25 spaces, the owner must scan every row to find a recipient. Create space still opens “Create your first space.” Chains appears only for connected spaces or an explicit hash. Its connections and log are read-only. New Transfer is disabled for a ready donor with only one space, without explaining that prerequisite. See `pages/SpaceListPage.tsx:7–33`, `pages/OnboardingPage.tsx:93`, `pages/SpaceDetailPage.tsx:257–307,359–374` and `pages/SpaceActions.tsx:280–306`.

**Recommended fix.** Add name search, plan capacity and a context-sensitive create action to the directory. Expose an empty Chains tab for eligible owners with a source, recipient and factor-mapping flow, or a prefilled API example. Explain propagation and one-time transfer at their respective action buttons. Link a single-space donor directly to recipient creation.

### 8. Administration · C · P0 for plan accuracy, P1 for account access

**What works.** Owners can rotate a key with confirmation and a grace period, inspect retention and usage, configure and test webhooks, view invoices and manage a subscription. Checkout supports an overlay and hosted fallback. Cancellation shows the effective cutoff and asks for confirmation. See `pages/SettingsPage.tsx:62–86,134–176,187–192`, `pages/BillingPage.tsx:42–78` and `components/shared/ApiProvider.tsx:82–107`.

**Where the buyer or owner gets stuck.** The plan dialog now includes five tiers with monthly prices, but its entitlements conflict with the public landing page. Landing paid CTAs say “Get Started” but open email. The mismatch in the table below can lead a buyer to select a tier missing the feature they came for. Separately, a valid owner with zero spaces is redirected away from Settings, so key rotation requires navigating through setup first. Webhook deletion fires immediately alongside Test. See `components/shared/ApiProvider.tsx:109–118`, `components/Shell.tsx:89–91`, `pages/SettingsPage.tsx:74–79` and `experiments/je-demo/brain.html:406–417`.

**Recommended fix.** Render landing and in-app plan comparisons from the hosted catalog. Highlight the current plan and the specific feature behind an upgrade prompt. Label sales inquiries accordingly. Allow Settings for empty tenants. Confirm webhook deletion with the destination URL and keep controls for role and plan restrictions visible with an explanation.

### Landing promises and missing customer-facing controls

| Promise | What the product exposes | Customer-facing change |
|---|---|---|
| Start Free and create an account on onboarding | Public email registration, immediate workspace connection and a copyable key are present. Recovery is missing from the UI. | Add the mailbox recovery handoff described in stage 2. |
| Starter chaining, Pro drift, advertised capacities | Landing lists Starter 3 spaces and Pro 10 spaces, 25 scans and drift. Hosted limits are Starter 5 spaces and Pro 15 spaces and 100 scans. Starter chaining is implemented. Drift requires Business. | Correct the public cards from the hosted catalog. See `experiments/je-demo/brain.html:406–416`, `hosted/jm_hosted/billing/tiers.py:26–31`, `hosted/jm_hosted/billing/feature_gate.py:14–16` and `components/shared/ApiProvider.tsx:112–117`. |
| Effective-dated policy routing and chained corrections | Space overview displays effective dates. The Chains tab displays existing mappings and propagation history. The wizard creates a space with a fixed oracle policy. | Add policy setup and first-chain controls or link to exact integration instructions in context. See landing lines 321 and 329, `pages/OnboardingPage.tsx:58–61` and `pages/SpaceDetailPage.tsx:93–106,257–307`. |
| Entity Memory, uncertainty review, cohort alerts and drift | All have real UI on eligible accounts. Entity detail shows history and shrinkage. Drift shows rolling accuracy, PSI and alerts. | Retain these views and make their actions discoverable from daily review. See `pages/EntityMemoryPanel.tsx:47–54,69–75`, `pages/DriftPanel.tsx:38–50` and stages 5–6. |
| Bootstrap from historical records | The eligible Scavenging tab opens Expertise review, which supports approved-source JSON, dry scans, preview and candidate ingest when policy permits. A business owner needs a scan ID or a valid source envelope to begin. | Put an example envelope and guided import at the demand summary. See landing lines 378–381 and `pages/ExpertiseWorkspace.tsx:193–248,526–565`. |
| Business GLVQ auto-switch and Enterprise SSO + audit log | The plan copy mentions GLVQ. The reviewed routes expose no owner switch/activation status, SSO entry or dedicated account audit-log browser. Space-level activity and receipt history cover some inspection needs. | Surface activation status and provide Enterprise configuration or support handoffs. Clarify which controls are available through integration or assisted setup. See landing lines 416–421, `App.tsx:22–32`, `pages/DashboardPage.tsx:145–157` and `pages/SettingsPage.tsx:154–186`. |

### Visual language and first impressions

The shell reads as one product. Warm neutral surfaces, amber primary actions, semantic status colors, system typography and shared badges carry from light Dashboard to dark Expert Panel. The saved mobile wizard has a readable single column and one prominent Get Started action. Mobile Settings keeps the same card treatment. On desktop, the expert’s action competes with gate diagnostics such as alpha and q. The Dashboard leads with monthly usage, although the lead’s first decision is often which queue needs attention. Reserve the most prominent card for the next operational action. See `styles/theme.css:1–48,156–196`, `styles/admin.css:1–8`, `pages/ExpertPanelPage.tsx:429–452`.

**VP of Operations.** The landing page describes a familiar handoff between experienced staff and new reviewers. On first visit the VP can register or try a demo. The welcome copy gives few clues about which decision their team could start with. With a provisioned tenant, the space cards and uncertainty queue could support a morning review. A visible queue count, an example invoice and an explanation of what the last verification changed would make it easier to decide whom to assign today.

**Developer.** API docs, receipts, idempotency and copyable integration examples make the product credible once connected. The break comes when moving from a successful wizard case to a first integration. Settings examples assume category `routine`, factor `severity` and separately supplied IDs. The wizard already knows the actual schema and receipt. Generate a runnable example for the selected space at completion, with credentials supplied through an environment variable. See `pages/adminShared.tsx:34–58` and `pages/OnboardingPage.tsx:116–121`.

**Flagship assessment.** The review workspace and transfer preview feel like production tools. The schema-dependent SDK examples, missing recovery and inconsistent purchase terms give parts of the journey a prototype feel. Visual polish already supports a pilot. Independent activation and trustworthy feedback determine readiness for paying customers.

### Ordered fix list and release checks

| Priority | Component-level change | Acceptance check |
|---|---|---|
| P0 | Align `experiments/je-demo/brain.html` and the `ApiProvider` plan dialog with the hosted catalog | Starter and Pro show the same prices, limits and feature boundaries on both sides of the purchase decision. Each CTA identifies whether it opens checkout or sales. |
| P1 | Add save-key guidance and recovery in `components/shared/ApiProvider.tsx` and `pages/OnboardingPage.tsx` | A returning owner who lost their key on a new device can regain access from either public entry screen. |
| P1 | Resume onboarding and explain verification in `pages/OnboardingPage.tsx` and `pages/Decisions.tsx` | Reload after creation, score the existing space, verify explicitly and see distinct messages for learned, recorded-only and pending results. |
| P1 | Add queue links to `pages/DashboardPage.tsx` and clarify evidence submission in `pages/ExpertPanelPage.tsx` | A lead reaches a named pending queue in one action. An expert can leave an unknown outcome pending and distinguish a saved correction from one that changed scoring. |
| P1 | Add directory search in `pages/SpaceListPage.tsx`, expose setup in `pages/SpaceDetailPage.tsx` and explain prerequisites in `pages/SpaceActions.tsx` | From Spaces, create a second space, discover how to connect it, and inspect the first propagation. A donor lacking a recipient has a clear next action. |
| P1 | Admit empty-tenant owners to `pages/SettingsPage.tsx` through `components/Shell.tsx` | An owner can rotate their key and inspect retention before creating a space. |
| P2 | Clarify public entry copy and emphasize signup in `components/shared/ApiProvider.tsx` | An operations lead can identify a first use case and start signup from the welcome screen. |
| P2 | Fix meter/category labels, scoped cohort links, impact terminology and webhook deletion in `pages/DashboardPage.tsx`, `pages/ExpertImpact.tsx` and `pages/SettingsPage.tsx` | A reviewer can identify the measured category, destination space and meaning of the impact metric. Deleting a webhook names the destination and requests confirmation. |
| P2 | Add space-specific SDK examples and a sample historical-source envelope in `pages/adminShared.tsx` and `pages/ExpertiseWorkspace.tsx` | A developer can replay a wizard case, and an eligible owner can preview a historical import using the supplied example. |

**Paid release check.** Have a new owner complete registration, first score, verification and plan selection from a clean browser. Then have a second reviewer find a pending case and explain whether their review changed scoring. Until those handoffs work without staff intervention, sell the experience as an assisted pilot.
