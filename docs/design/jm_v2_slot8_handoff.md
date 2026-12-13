# Slot 8 relationship and final-observation contract

An edge has immutable identity. Replace it by unlinking and creating a new edge. Both endpoints belong to the same tenant and space. For one-hop extraction, the deployed declarations are:

| Relationship | Outgoing endpoint | Incoming endpoint | Maximum outgoing / incoming |
| --- | --- | --- | --- |
| intake | project (encounter) | system (intake measurements) | 1 / 1 |
| member | project | person | 32 / 32 |
| parent | project (child) | project (parent) | 1 / 32 |

An issued entity receipt binds its subject revision and map revision. Each participating edge contributes its immutable ID and revision (1), the neighboring subject ID and its revision. The dependency row belongs to the receipt and survives unlinking. The erase transaction selects receipts by either the scored entity or a historical source. Restore replay applies the same selection against the restored product before admission.

## Interface for the two Slot 9 consumers

When a verification becomes final for the first time, the verify transaction can supply the following values to a registered consumer:

| Field | Contract |
| --- | --- |
| tenant_id, space_id, receipt_id | Scoped identity of the issued decision |
| entity_id, agent_id | Issued subject and partition, nullable for raw and unattributed decisions |
| epoch | Issued epoch on the receipt, including zero for compatibility |
| observation_id, observed_at | Final observation identity and source timestamp in UTC |
| changed_fields | Ordered declared field paths paired with their committed revisions |

Consumers deduplicate by scoped receipt and final observation. A late final retains its issued epoch. A consumer stores source and edge provenance alongside each contribution. Erasure removes those contributions and cancels pending work that names the erased source, including during restore replay.

The propagation and agent branches each register a dedicated router and worker handler behind their own deployment flag at integration. A disabled handler leaves ordinary score and verify available. Registration uses the existing hosted and combined app mounts and both worker entry points.
