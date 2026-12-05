# Industry Data Safety Patterns — Decision Models & Data Labeling Vendors

**Date:** December 3, 2026
**Purpose:** Reference document for jm-service and DLJ data-safety design. Captures how competitors and adjacent vendors handle enterprise data privacy.
**Usage:** Read this before designing data-safety features for either product. Place in `jm-service/docs/design/` and `dlj/docs/design/` (symlink or copy).

---

## Part 1: Decision Model Vendors (Jev/TypeSafe ecosystem)

### TypeSafe (Jev) — Cloud-only, trust-based

| Aspect | Detail | Source |
|---|---|---|
| **Deployment** | Cloud-only. No self-hosted option. No open weights. | [Sovereign AI analysis](https://jwatte.com/blog/typesafe-jev-system-one-sovereign-ai-stack.md) |
| **What they see** | Whatever text/JSON the customer puts in `state`. Full freeform content crosses the boundary. No automatic redaction. | [jev101.org privacy guide](https://jev101.org/guides/jev-privacy-guide) |
| **Training policy** | "We will not train or fine tune any AI models on your prompts or other Input." BUT: Master Customer Agreement grants perpetual rights to derive "Telemetry" from your use, which TypeSafe may use without restriction to improve products. | [Greenlit Books analysis](https://greenlitbooks.com/field-notes/is-jev-safe) |
| **Retention** | No published period. DPA says "as long as necessary." Zero Data Retention (ZDR) available to enterprise customers only, through sales negotiation. Must be written into signed DPA. | [jev101.org privacy guide](https://jev101.org/guides/jev-privacy-guide) |
| **Certifications** | SOC 2 Type II (confirmed by VTI, score 58/100, report gated behind NDA). No ISO 27001. No HIPAA BAA (unverified). No FedRAMP, PCI DSS, HITRUST. | [Vendor Trust Index profile](https://vendortrustindex.com/vendors/jev) |
| **Data residency** | US only (AWS). No EU/UK/Canadian option. No region choice. | [NeuralTrust security review](https://neuraltrust.ai/blog/jev-typesafe-ai-security) |
| **Encryption** | At rest and in transit (per Trust Center). No customer-managed keys documented. | [VTI profile](https://vendortrustindex.com/vendors/jev) |
| **Subprocessors** | 6, all US: AWS, Modal, Nebius, CoreWeave, Slack, Google Workspace. 15-day objection window. | [jev101.org](https://jev101.org/guides/jev-privacy-guide) |
| **DPA** | EU SCCs (Module 2+3), UK Addendum, 72-hour breach notice, annual audit right, Irish governing law. | [jev101.org](https://jev101.org/guides/jev-privacy-guide) |
| **Liability** | Capped at max($50, 12 months' fees). Lost data excluded. Customers prohibited from running security tests. | [Greenlit Books](https://greenlitbooks.com/field-notes/is-jev-safe) |
| **Enterprise answer** | "Redact before you send." Community middleware examples (regex for email/phone/card). `system-one-adapter-python` (MIT) lets same code route to local vLLM/llama.cpp, but accuracy drops (0.704 vs 0.966). | [Sovereign AI analysis](https://jwatte.com/blog/typesafe-jev-system-one-sovereign-ai-stack.md) |
| **Known incidents** | ~670 lookalike domains (Sep 2026). 59% prompt injection success rate (Check Point). 48-hour console auth outage (Sep 2026). No confirmed customer data breach. | [VTI profile](https://vendortrustindex.com/vendors/jev) |

**Key gap:** Jev sees whatever you put in `state`. No structural boundary. Data safety is entirely the customer's responsibility.

### Kev (Jared Palmer) — Self-hosted, Jev-compatible

| Aspect | Detail |
|---|---|
| **Deployment** | Self-hosted only. Apache 2.0. 0.8B to 27B parameters. |
| **What they see** | Nothing — customer runs the model. |
| **Jev compatibility** | Implements Jev's `system_one` API. Drop-in replacement. |
| **Learning** | Supports fine-tuning on labeled examples. No verification, no conservation gate, no oracle. |
| **Enterprise answer** | Full data sovereignty by design — it's a model you run yourself. |

**Key insight:** Kev proves that the "data never leaves" answer for decision models is self-hosting. But Kev has no learning from verified outcomes, no conservation, no receipts.

### Cloudflare Clef — Edge deployment option

| Aspect | Detail |
|---|---|
| **Deployment** | Workers AI (Cloudflare's edge). Also downloadable (Apache 2.0 for Clef Flash). |
| **What they see** | Workers AI sees the request. Self-hosted sees nothing. |
| **Pricing** | $0.038/M tokens (Flash), $0.24/M (full Clef). |
| **Enterprise answer** | Self-host the Apache 2.0 model, or run on Workers AI with Cloudflare's existing compliance (SOC 2, ISO 27001, PCI DSS). |

### Other decision model vendors

| Vendor | Deployment | Data handling |
|---|---|---|
| OpenAI Decisions API | Cloud-only | Same as OpenAI API: DPA, ZDR option, SOC 2, no self-hosted |
| Microsoft Decision-1 | Via Foundry / OpenRouter | Azure compliance stack applies |
| Perplexity pplx-decider | Cloud API + downloadable weights (Apache 2.0) | Self-host option via open weights |
| Liquid D1 | Cloud API + open weights (3B, 600M) | Self-host option |
| Together Tev | Cloud API + downloadable | Self-host option |
| Mammoth-1 (Baseten) | Self-hosted only (MIT) | Full customer control |
| H2O Lightning | Self-hosted only (Apache 2.0) | Full customer control |

**Pattern summary for decision models:**
- Cloud-only vendors (Jev, OpenAI): "trust us + redact + negotiate ZDR"
- Open-weight vendors (Kev, Clef Flash, pplx, Mammoth): "run it yourself"
- Nobody offers: verified learning + conservation + receipts at any deployment mode

---

## Part 2: Data Labeling Vendors

### Scale AI — Full custody model

| Aspect | Detail | Source |
|---|---|---|
| **Pattern** | Full custody. Customer sends raw data to Scale for labeling. | [scale.com/security](https://scale.com/security) |
| **What they see** | Everything — raw images, documents, text, PII, PHI. Scale's annotators work directly on customer data. | Industry standard for managed labeling |
| **Certifications** | SOC 2 Type II, ISO 27001:2022, **FedRAMP High**, **DoD IL4 Provisional Authorization** (DISA). Most certified labeling vendor. | [scale.com/security](https://scale.com/security) |
| **Self-hosted** | No. Scale is a managed service — their workforce labels your data. |  |
| **Data handling** | Trust Center at trust.scale.com. Detailed security reports available under NDA. | [scale.com/security](https://scale.com/security) |
| **Enterprise answer** | Heavy certification investment. FedRAMP + IL4 means US government classified data can go to Scale. The certification IS the product for sensitive verticals. |  |

**Key insight:** Scale's approach is "we'll hold your most sensitive data, and we'll prove we're trustworthy with FedRAMP High + DoD IL4." This costs millions to maintain. Not viable for a pre-revenue startup.

### Labelbox — Delegated access model

| Aspect | Detail | Source |
|---|---|---|
| **Pattern** | Delegated access. Data stays in customer's cloud (S3/GCS). Labelbox gets IAM read-only access via signed URLs. | [Labelbox delegated access blog](https://labelbox.com/blog/simplify-your-data-security-with-iam-delegated-access) |
| **What they see** | Sees data transiently during labeling sessions (annotators view it in Labelbox's UI). "Deletes the assets from our servers as soon as processing is complete." Does NOT store raw content long-term. | [Labelbox delegated access](https://labelbox.com/blog/simplify-your-data-security-with-iam-delegated-access) |
| **Storage architecture** | Customer controls access at bucket/path level. Integrations per dataset/project. Read-only permissions. No proxy server needed from customer side. | [Labelbox docs](https://docs.labelbox.com/docs/iam-delegated-access) |
| **Certifications** | SOC 2 Type II, ISO 27001, HIPAA compliance program, GDPR, CCPA. | [Labelbox security](https://labelbox.com/company/security/) |
| **Encryption** | AES-256 at rest, TLS 1.2+ in transit, Google Cloud KMS. | [Labelbox security](https://labelbox.com/company/security/) |
| **Auth** | SSO (Auth0), MFA, least-privilege admin access, logged/monitored cloud access. | [Labelbox security](https://labelbox.com/company/security/) |
| **Agent controls** | Sandboxed execution for Recursion Managed Agents. Write-only vault for credentials. Per-tool permissions. Full audit transcript. | [Labelbox security](https://labelbox.com/company/security/) |
| **Training policy** | "Labelbox will never use customer data to train models for our own use." | [Labelbox delegated access](https://labelbox.com/blog/simplify-your-data-security-with-iam-delegated-access) |
| **Self-hosted** | No fully self-hosted option. Hybrid: data in customer cloud, app in Labelbox cloud. | [Labelbox security](https://labelbox.com/company/security/) |

**Key insight:** Labelbox's delegated access is relevant for labeling UI (annotators need to SEE the data). DLJ is a post-labeling quality scorer — it doesn't display assets to annotators, so it needs LESS access than Labelbox.

### HumanSignal (Label Studio) — Data bypass model

| Aspect | Detail | Source |
|---|---|---|
| **Pattern** | Data bypass. "Data is loaded directly into the annotator browser, bypassing our servers." Data streams from customer storage to browser. HumanSignal server sees only metadata. | [HumanSignal security](https://humansignal.com/security) |
| **What they see** | Metadata only: project structure, task assignments, annotations (labels, bounding boxes, text spans). NOT the underlying content (images, documents, audio). | [HumanSignal security](https://humansignal.com/security) |
| **Architecture** | Split: HumanSignal VPC (app server + metadata DB) and Customer VPC (input data storage). Data loaded via restricted storage keys + time-limited pre-signed URLs. | [HumanSignal security](https://humansignal.com/security) |
| **Certifications** | SOC 2 Type II, HIPAA compliance. | [HumanSignal security](https://humansignal.com/security) |
| **Encryption** | At rest + in transit. TLS for app, PostgreSQL (SSL), Redis (TLS + client cert). Passwords hashed. API tokens resettable. | [HumanSignal security](https://humansignal.com/security) |
| **Auth** | SAML 2.0 SSO (AD, Okta, OneLogin, Ping), LDAP, SCIM 2.0 for user provisioning, RBAC. | [HumanSignal security](https://humansignal.com/security) |
| **Self-hosted** | Yes. Label Studio open source (Apache 2.0) + Label Studio Enterprise (self-hosted, on-prem). Also available on AWS Marketplace. | [HumanSignal enterprise](https://humansignal.com/goenterprise) |
| **VPN option** | Customers can enable VPN connection to protect data URLs. | [HumanSignal security](https://humansignal.com/security) |

**Key insight:** HumanSignal's data-bypass model is the most relevant pattern for DLJ. The server processes metadata (annotations, agreement scores, label classes) while raw content stays in the customer's storage. DLJ's quality scoring works on the same metadata — it doesn't need to render images or display documents.

### Snorkel AI — Customer-deployed model

| Aspect | Detail | Source |
|---|---|---|
| **Pattern** | Customer-deployed. Kubernetes-native. Runs in customer's private cloud, public cloud, or Snorkel's cloud. | [Snorkel enterprise](https://snorkel.ai/snorkel-flow-platform/enterprise/) |
| **What they see** | In self-hosted mode: nothing. In Snorkel-hosted mode: everything. Customer chooses. | [Snorkel enterprise](https://snorkel.ai/snorkel-flow-platform/enterprise/) |
| **Deployment** | Tested on AWS, Azure, GCP, OpenShift. Kubernetes-native. | [Snorkel enterprise](https://snorkel.ai/snorkel-flow-platform/enterprise/) |
| **Certifications** | SOC 2 Type II (annual), HIPAA compliant. | [Snorkel enterprise](https://snorkel.ai/snorkel-flow-platform/enterprise/) |
| **Key differentiator** | Programmatic labeling — reduces data exposure by minimizing human contact with raw data. Labeling functions operate on metadata/features, not raw content. | [Snorkel blog](https://snorkel.ai/blog/how-programmatic-labeling-can-minimize-data-exposure/) |

**Key insight:** Snorkel's programmatic labeling approach is philosophically aligned with DLJ's quality scoring — both operate on label metadata/statistics rather than raw content. Snorkel's self-hosted Kubernetes deployment is the enterprise pattern.

### Kili Technology — Three-tier model

| Aspect | Detail | Source |
|---|---|---|
| **Pattern** | Three deployment modes: SaaS, Hybrid (data in customer storage), Full on-premise. | [Kili secure labeling guide](https://kili-technology.com/blog/secure-data-labeling-guide-how-to-protect-sensitive-data-in-ai-annotation-operations) |
| **SaaS mode** | Platform + data both in Kili's cloud. For non-sensitive data. | [Kili](https://kili-technology.com/blog/secure-data-labeling-guide-how-to-protect-sensitive-data-in-ai-annotation-operations) |
| **Hybrid mode** | Platform in Kili's cloud, data in customer's storage via remote storage integrations. | Same |
| **On-premise** | Everything on customer's infrastructure. For classified/defense data, strict residency. | Same |
| **Access controls** | Project-level isolation. Role-based (Admin, Manager, Reviewer, Labeler). Annotator anonymization (blind review). Step separation (can't review own work). MFA, SSO (OAuth2/OIDC), auto-logout. | Same |
| **Auditability** | Label-level provenance (who, when, which guidelines). Multi-step review with configurable sampling. Honeypot tasks, consensus scoring. Issue tracking per label. | Same |

**Key insight:** Kili's three-tier model (SaaS / Hybrid / On-premise) maps cleanly to DLJ's needs: hosted for SMB, self-hosted for enterprise.

### Supervisely — Air-gapped option

| Aspect | Detail |
|---|---|
| **Pattern** | Self-hosted with air-gapped deployment option. |
| **Enterprise answer** | Fully disconnected from internet. For defense/government use cases. |

### CVAT (Intel) — Pure open source

| Aspect | Detail |
|---|---|
| **Pattern** | Self-hosted only. Open source (MIT). |
| **Enterprise answer** | Customer runs everything. No vendor data access. |

---

## Part 3: Pattern Summary — Decision Matrix

| Pattern | Who uses it | What vendor sees | Customer effort | Cert needed | DLJ fit | jm-service fit |
|---|---|---|---|---|---|---|
| **Full custody** | Scale AI | Everything | Low | FedRAMP/IL4 | ❌ Not needed | ❌ Not needed |
| **Trust + redact** | Jev, OpenAI | Whatever customer sends | Low (redaction) | SOC 2 | ⚠️ Partial | ❌ Already better |
| **Delegated access** | Labelbox | Transient view, delete after | Medium (IAM setup) | SOC 2 + HIPAA | ⚠️ DLJ doesn't need to view | ❌ Not relevant |
| **Data bypass (metadata-only)** | HumanSignal, Snorkel | Metadata only | Medium | SOC 2 + HIPAA | ✅ **Best fit** | ✅ Already the design |
| **Self-hosted** | Kev, Snorkel, Kili, Label Studio, CVAT | Nothing | High (ops burden) | None (customer's certs) | ✅ Enterprise tier | ✅ Enterprise tier |
| **Three-tier (SaaS/Hybrid/Self-hosted)** | Kili | Mode-dependent | Customer chooses | Mode-dependent | ✅ **DLJ model** | ✅ **jm-service model** |

---

## Part 4: Recommended Pattern for Dakshineshwari Products

### jm-service: Factor-Only Ingestion (confirmed)

Already stronger than Jev by architecture. 6 floats cross the boundary. PII validator enforces. Self-hosted package for enterprise. No change needed from prior design.

### DLJ: Metadata-Only Ingestion (HumanSignal pattern, adapted)

DLJ is a post-labeling quality scorer, not a labeling UI. It needs annotation metadata (label class, annotator ID, agreement, bbox/span coordinates, asset reference) but NOT raw content. The HumanSignal data-bypass model — adapted for quality scoring instead of annotation — is the right fit.

**Text-label exception:** NER/classification/sentiment exports embed source text inline. Three-tier mitigation: strip-by-default, opt-in with consent (SMB), self-hosted (enterprise).

### Shared: Three-Tier Deployment (Kili pattern)

| Tier | jm-service | DLJ |
|---|---|---|
| **Hosted (SMB)** | Factor-only API on Railway | Metadata-only ingestion, text opt-in |
| **Hybrid (mid-market)** | Factor-only + customer-managed DB | Metadata-only + customer stores labels |
| **Self-hosted (enterprise)** | Full Apache 2.0 deployment in customer VPC | Full Apache 2.0 deployment in customer VPC |

---

## Sources

### Decision models
- [TypeSafe Jev privacy guide](https://jev101.org/guides/jev-privacy-guide)
- [Jev security & compliance (VTI 58)](https://vendortrustindex.com/vendors/jev)
- [Is Jev safe? (Greenlit Books)](https://greenlitbooks.com/field-notes/is-jev-safe)
- [Jev sovereign AI stack](https://jwatte.com/blog/typesafe-jev-system-one-sovereign-ai-stack.md)
- [Jev enterprise security risks (NeuralTrust)](https://neuraltrust.ai/blog/jev-typesafe-ai-security)
- [Enterprise risks of Jev (Level Up)](https://levelup.gitconnected.com/the-risks-of-using-jev-ai-in-enterprise-software-5d39ffc72842)

### Data labeling vendors
- [Scale AI security](https://scale.com/security)
- [Labelbox security](https://labelbox.com/company/security/)
- [Labelbox delegated access](https://labelbox.com/blog/simplify-your-data-security-with-iam-delegated-access)
- [HumanSignal security](https://humansignal.com/security)
- [HumanSignal enterprise](https://humansignal.com/goenterprise)
- [Snorkel AI enterprise](https://snorkel.ai/snorkel-flow-platform/enterprise/)
- [Snorkel programmatic labeling + data exposure](https://snorkel.ai/blog/how-programmatic-labeling-can-minimize-data-exposure/)
- [Kili secure labeling guide](https://kili-technology.com/blog/secure-data-labeling-guide-how-to-protect-sensitive-data-in-ai-annotation-operations)

### Regulatory context
- EU AI Act high-risk obligations (enforceable Dec 2027): documented data governance for training data
- NIST AI Risk Management Framework: data governance at foundation
- FTC Safeguards Rule (June 2023): applies to auto dealerships (CDK context)

---

*Reference document · Dakshineshwari LLC · December 2026*
*Place in jm-service/docs/design/ and dlj/docs/design/ for Codex access*
