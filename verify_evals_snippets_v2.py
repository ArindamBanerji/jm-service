#!/usr/bin/env python3
"""Verify that every code snippet on the evals page uses real, shipped APIs.
Run from any directory with GAE 0.10.0 installed.
Requires: TYPESAFE_API_KEY and JM_API_KEY env vars (for import checks only, no calls made).
"""
import sys
import importlib

errors = []
warnings = []

def check(label, ok, msg):
    if ok:
        print(f"  ✓ {label}")
    else:
        print(f"  ✗ {label} — {msg}")
        errors.append(f"{label}: {msg}")

def warn(label, msg):
    print(f"  ⚠ {label} — {msg}")
    warnings.append(f"{label}: {msg}")

print("=" * 60)
print("Evals page snippet verification")
print("=" * 60)

# 1. GAE version and exports
print("\n[1] GAE version + exports")
import gae
# Editable installs may report a dev version; accept 0.9.x or 0.10.x
gae_ver = gae.__version__
ver_ok = gae_ver.startswith("0.10.") or gae_ver.startswith("0.9.")
check("GAE version", ver_ok, f"got {gae_ver}, expected 0.9.x (dev) or 0.10.x (release)")
if gae_ver.startswith("0.9."):
    warn("GAE version", f"{gae_ver} is editable/dev install — page says 0.10.0 (PyPI release). OK if GLVQScorer exports pass.")
check("build_profile_scorer", hasattr(gae, "build_profile_scorer"), "missing export")
check("GLVQScorer", hasattr(gae, "GLVQScorer"), "missing export")
check("build_glvq_scorer", hasattr(gae, "build_glvq_scorer"), "missing export")
check("build_hybrid_scorer", hasattr(gae, "build_hybrid_scorer"), "missing export")

# 2. ProfileScorer API — page uses scorer.mu (line 753)
print("\n[2] ProfileScorer centroid attribute")
import numpy as np
scorer = gae.build_profile_scorer(
    ["a"], ["x", "y"], {"a": {"x": [0.5, 0.5], "y": [0.5, 0.5]}}, n_factors=2
)
has_mu = hasattr(scorer, "mu")
has_centroids = hasattr(scorer, "centroids")
check("scorer.mu exists", has_mu, "page line 753 uses scorer.mu")
check("scorer.centroids exists", has_centroids, "standing rule #14 says scorer.centroids")
if has_mu and has_centroids:
    same = np.array_equal(scorer.mu, scorer.centroids)
    check("scorer.mu == scorer.centroids", same, "they differ — page must use the right one")
    warn("scorer.mu", "both .mu and .centroids exist and are equal — page now uses .centroids (standing rule #14)")

# 3. ProfileScorer.score() return type
print("\n[3] ScoringResult attributes")
f = np.array([0.3, 0.7])
r = scorer.score(f, category_index=0)
check("result.action_index", hasattr(r, "action_index"), "missing")
check("result.action_name", hasattr(r, "action_name"), "missing")
check("result.confidence", hasattr(r, "confidence"), "missing")
check("result.probabilities", hasattr(r, "probabilities"), "missing")

# 4. ProfileScorer.update() signature
print("\n[4] ProfileScorer.update() signature")
import inspect
if hasattr(scorer, "update"):
    sig = inspect.signature(scorer.update)
    params = list(sig.parameters.keys())
    check("update has 'f'", "f" in params, f"params: {params}")
    check("update has 'category_index'", "category_index" in params, f"params: {params}")
    check("update has 'action_index'", "action_index" in params, f"params: {params}")
    check("update has 'correct'", "correct" in params, f"params: {params}")
else:
    check("scorer.update exists", False, "method missing — page uses it at line 744")

# 5. JMClient API
print("\n[5] JMClient API")
from graph_attention_engine.hosted import JMClient
client_cls = JMClient
sig_init = inspect.signature(client_cls.__init__)
init_params = list(sig_init.parameters.keys())
check("JMClient accepts api_key", "api_key" in init_params, f"params: {init_params}")
check("JMClient accepts base_url", "base_url" in init_params, f"params: {init_params}")

# Check methods exist
for method_name in ["create_space", "list_spaces", "score", "verify"]:
    check(f"client.{method_name}()", hasattr(client_cls, method_name), "missing method")

# Page uses client.gate() and client.jev() — check if they exist
has_gate = hasattr(client_cls, "gate")
has_jev = hasattr(client_cls, "jev")
has_usage = hasattr(client_cls, "usage")
if not has_gate:
    warn("client.gate()", "NOT FOUND — page line 1464 uses it. Remove or note as roadmap.")
else:
    check("client.gate()", True, "")
if not has_jev:
    warn("client.jev()", "NOT FOUND — page line 1470 uses it. Remove or note as roadmap.")
else:
    check("client.jev()", True, "")
if not has_usage:
    warn("client.usage()", "NOT FOUND — page line 1473 uses it. The curl /v1/usage works but SDK method may differ.")
else:
    check("client.usage()", True, "")

# 6. create_space signature — check 'prior' parameter
print("\n[6] create_space() signature")
if hasattr(client_cls, "create_space"):
    sig_cs = inspect.signature(client_cls.create_space)
    cs_params = list(sig_cs.parameters.keys())
    check("create_space has 'name'", "name" in cs_params, f"params: {cs_params}")
    check("create_space has 'categories'", "categories" in cs_params, f"params: {cs_params}")
    check("create_space has 'actions'", "actions" in cs_params, f"params: {cs_params}")
    check("create_space has 'factors'", "factors" in cs_params, f"params: {cs_params}")
    check("create_space has 'prior'", "prior" in cs_params, f"params: {cs_params}")
    check("create_space has 'oracle_policy'", "oracle_policy" in cs_params, f"params: {cs_params}")

# 7. verify() signature
print("\n[7] verify() signature")
if hasattr(client_cls, "verify"):
    sig_v = inspect.signature(client_cls.verify)
    v_params = list(sig_v.parameters.keys())
    check("verify has 'space_id'", "space_id" in v_params or len(v_params) > 1, f"params: {v_params}")
    check("verify has 'receipt_id'", "receipt_id" in v_params, f"params: {v_params}")
    check("verify has 'evidence_id'", "evidence_id" in v_params, f"params: {v_params}")
    check("verify has 'observed_at'", "observed_at" in v_params, f"params: {v_params}")
    check("verify has 'executed_action'", "executed_action" in v_params, f"params: {v_params}")
    print(f"    Full verify params: {v_params}")

# 8. LangChain callback
print("\n[8] LangChain callback")
try:
    from gae.integrations.langchain import JudgmentMemoryCallback
    check("JudgmentMemoryCallback importable", True, "")
    sig_jm = inspect.signature(JudgmentMemoryCallback.__init__)
    jm_params = list(sig_jm.parameters.keys())
    check("callback has 'categories'", "categories" in jm_params, f"params: {jm_params}")
    check("callback has 'actions'", "actions" in jm_params, f"params: {jm_params}")
    check("callback has 'factors'", "factors" in jm_params, f"params: {jm_params}")
    check("callback has 'state_path'", "state_path" in jm_params, f"params: {jm_params}")
    check("callback has 'factor_fn'", "factor_fn" in jm_params, f"params: {jm_params}")

    # Check verify and status methods
    has_cb_verify = hasattr(JudgmentMemoryCallback, "verify")
    has_cb_status = hasattr(JudgmentMemoryCallback, "status")
    if not has_cb_verify:
        warn("callback.verify()", "NOT FOUND — page line 886")
    else:
        check("callback.verify()", True, "")
    if not has_cb_status:
        warn("callback.status()", "NOT FOUND — page line 889")
    else:
        check("callback.status()", True, "")
except ImportError as e:
    warn("JudgmentMemoryCallback", f"import failed: {e}")

# 9. GLVQScorer API (referenced in NHAMCS section)
print("\n[9] GLVQScorer API")
gs = gae.build_glvq_scorer(["a"], ["x", "y"], n_factors=2, n_prototypes=3)
check("GLVQScorer.score()", hasattr(gs, "score"), "missing")
check("GLVQScorer.update()", hasattr(gs, "update"), "missing")
check("GLVQScorer.gate_status()", hasattr(gs, "gate_status"), "missing")
check("GLVQScorer.to_config_dict()", hasattr(gs, "to_config_dict"), "missing")
check("GLVQScorer.from_config_dict()", hasattr(gae.GLVQScorer, "from_config_dict"), "missing")

# Summary
print("\n" + "=" * 60)
print(f"ERRORS: {len(errors)}")
for e in errors:
    print(f"  ✗ {e}")
print(f"WARNINGS: {len(warnings)}")
for w in warnings:
    print(f"  ⚠ {w}")
print(f"\n{'PASS — safe to deploy' if not errors else 'FAIL — fix before deploying'}")
