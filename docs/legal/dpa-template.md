# Data Processing Addendum — Template

Customer: __________ · Processor: Dakshineshwari LLC · Service(s): __________ · Effective date: __________

Proposed product commitments for the hosted services. Complete the applicable schedule and review with counsel at the first enterprise request, before signature. The customer designates its authorized deletion contact and controls what it submits.

## jm-service

1. **Factor-only decision processing.** The customer runs `compute_factors()` and resolves raw outcome evidence within its own infrastructure. JM processes normalized factors in [0,1], bounded opaque references and tags, and the minimum action, timing and verification metadata needed for receipts. A six-factor space sends six values. Customer records, transaction descriptions and source documents stay with the customer. Account administration and billing use separate contact and payment records.
2. **No shared training or decision-content telemetry.** JM uses verified outcomes only to update that customer's isolated tensor and gate. JM does not use customer data to train general or cross-tenant models, share tenant data with other tenants, or collect telemetry on decision content. Operational counters exclude decision payloads.
3. **Deletion and ZDR.** Delete tenant decision data, tensors, audit data and API keys within 30 days of termination or an authorized written request, including backup expiry or irreversible erasure. For ZDR tenants, factor vectors are transient at score and admitted verification and are never persisted by JM. JM retains limited receipts (time, space, category, reference, action, score and verdict), counts and the current tenant model until deletion.

## DLJ

1. **Metadata-only ingestion by default.** DLJ strips source text and image, video and audio content before storage. It retains quality metadata including label classes, bounding boxes, span offsets, confidence, asset filename references, timestamps and pseudonymous annotator IDs. An authorized project owner can explicitly enable retention of PII-screened source text for that project. The customer controls content in a self-hosted deployment.
2. **No shared training or label-content telemetry.** DLJ uses annotation metadata to calculate quality signals for the customer. It does not use customer annotations to train shared models or collect label content for telemetry. The customer holds the mapping from pseudonyms to people.
3. **Deletion and text expiry.** Delete project data and retained derivatives, including recoverable backups, within 30 days of termination or authorized written request. Consented text expires on the project TTL (default 90 days). Withdrawal or a deletion request blocks further access and starts erasure. The earlier applicable deadline governs. The customer operates deletion on its own self-hosted infrastructure.

For signature, specify processing instructions, security controls, subprocessors, incident contacts, assistance and audit arrangements, and applicable transfer terms. Identify any legally required billing records separately from product data. Record deletion completion for the customer's authorized contact.
