# EXP-EX-4 — Product value assessment

## Decision

**CONTINUE experiments, defer production extraction.**

## Three lenses

1. No customer has asked for text-in extraction in the current record. This
   makes the request signal negative.
2. Text-in can change the buying tier for the Zapier, Make, and n8n operations
   segment. A webhook-to-factors path removes the need for a custom extraction
   service and can move a qualified prospect from no purchase to Starter or
   Pro. This is a plausible tier expansion, but it is not validated demand.
3. The fastest credible path to a first extraction customer is an existing
   customer with a repeated text workflow and a controlled pilot. With one
   design partner and an external provider, the estimate is three to six
   months after the customer asks and supplies reviewed examples. A general
   self-serve launch would take longer.

The competitive reframe is decisive for sequencing. Bundling extraction may
lower the barrier to the accumulated-learning product, which is the moat, but
extraction remains a feature. Experiments should establish safety and utility
before implementation. Product engineering should continue to prioritize
Entity Memory, tiering, and customer discovery.
