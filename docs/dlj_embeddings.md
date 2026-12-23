# DLJ image-label review

Create a space with `oracle_policy="dlj"`. Owner and verifier keys can use the following space routes under `/v1` or the combined application's `/jm/v1`.

| Route | Behavior |
| --- | --- |
| `POST /spaces/{id}/gold-labels` | Submit 1–100 expert labels in a single transaction. Each needs a unique `reference_id`, a configured `category` and the space's named `factors`. Quality is 1. An optional `label` defaults to the category. |
| `GET /spaces/{id}/cold-start` | Reports gold coverage by category and progress toward the first 100 labels. Metadata-only labels count toward this target. |
| `POST /spaces/{id}/mislabel/detect` | Supply a reference, proposed label, category and optional base64 image. An existing binding lets the caller omit the image. The result includes prototype distance, agreement with up to five neighbors, their labels and a review recommendation. |

Gold decisions count as reported final evidence in the category's existing conservation window. Importing them skips model scoring and learning. Spaces that require signed evidence retain that requirement. Image embeddings require a tenant that permits data retention.

Detection needs five image-bearing gold labels in the category. A query holds out its own reference. A finalized ordinary receipt with an image contributes its resolved label. An image supplied during detection can bind to an existing receipt for the same reference and category. A conflicting replacement returns HTTP 409. Review starts above 0.5 and likely mislabel starts above 0.8.

**This release uses simulated embeddings.** `SIMULATED_EMBEDDING = True`. A seeded NumPy generator maps image bytes to a deterministic unit vector with 768 components. Different images have no learned visual relationship. The reported risk exercises the review workflow and has no calibrated interpretation as a probability of a real labeling error. The research AUROC figures apply to a different encoder and evaluation.

The service persists vectors for bound references. The derived-vector cache uses the SHA-256 content digest and encoder namespace, holds up to 4,096 entries, and stores no image bytes. Set `JM_EMBEDDING_CACHE_DIR` to choose its location. Each decoded image is limited to 2 MiB and a batch can contain up to 16 MiB of encoded images. A future encoder needs a separate versioned namespace and re-embedding of its reference corpus before its vectors can be compared.
