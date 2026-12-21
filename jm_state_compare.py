"""
JM State Dump Comparator
Compares two --dump outputs from jm_production_test_suite_v9.py

Usage:
  python jm_state_compare.py local_dump.json railway_dump.json
"""
import json, sys

def fmt(v, max_len=120):
    s = json.dumps(v, default=str)
    return s if len(s) <= max_len else s[:max_len] + "..."

def compare_snapshots(local, railway):
    diffs = []
    for sl, sr in zip(local["snapshots"], railway["snapshots"]):
        label = sl["label"]
        snap_diffs = []
        all_keys = sorted(set(list(sl["data"].keys()) + list(sr["data"].keys())))
        for k in all_keys:
            lv = sl["data"].get(k)
            rv = sr["data"].get(k)
            if lv == rv:
                continue
            # Deep compare for structured data
            if isinstance(lv, dict) and isinstance(rv, dict):
                diff_fields = []
                all_f = sorted(set(list(lv.keys()) + list(rv.keys())))
                for f in all_f:
                    if lv.get(f) != rv.get(f):
                        diff_fields.append(f"    {f}: local={fmt(lv.get(f), 60)}  railway={fmt(rv.get(f), 60)}")
                if diff_fields:
                    snap_diffs.append({"key": k, "detail": diff_fields})
            else:
                snap_diffs.append({"key": k, "detail": [
                    f"    local:   {fmt(lv, 80)}",
                    f"    railway: {fmt(rv, 80)}"
                ]})
        if snap_diffs:
            diffs.append({"label": label, "diffs": snap_diffs})
    return diffs

def main():
    if len(sys.argv) < 3:
        print("Usage: python jm_state_compare.py <local_dump.json> <railway_dump.json>")
        sys.exit(1)

    with open(sys.argv[1]) as f:
        local = json.load(f)
    with open(sys.argv[2]) as f:
        railway = json.load(f)

    print(f"{'='*70}")
    print("JM STATE DUMP COMPARISON")
    print(f"{'='*70}")
    print(f"  Local:   {local['meta']['target']}  ({local['meta']['total_pass']}p/{local['meta']['total_fail']}f)")
    print(f"  Railway: {railway['meta']['target']}  ({railway['meta']['total_pass']}p/{railway['meta']['total_fail']}f)")
    print(f"{'='*70}")

    # Compare snapshot counts
    if len(local["snapshots"]) != len(railway["snapshots"]):
        print(f"\n⚠ Snapshot count mismatch: local={len(local['snapshots'])}, railway={len(railway['snapshots'])}")
        print("  (Test may have aborted early on one side)")

    diffs = compare_snapshots(local, railway)

    if not diffs:
        print("\n✓ All snapshots IDENTICAL — internal state matches between local and Railway.")
        sys.exit(0)

    total_diffs = sum(len(d["diffs"]) for d in diffs)
    print(f"\n✗ {total_diffs} differences found across {len(diffs)} snapshots:\n")

    for snap in diffs:
        print(f"  ┌─ {snap['label']} ─────────────────────")
        for d in snap["diffs"]:
            print(f"  │ {d['key']}:")
            for line in d["detail"]:
                print(f"  │ {line}")
        print(f"  └────────────────────────────────────")

    # Summary table
    print(f"\n{'─'*70}")
    print("SUMMARY — Fields that differ:")
    print(f"{'─'*70}")
    seen = set()
    for snap in diffs:
        for d in snap["diffs"]:
            key = f"{snap['label']}/{d['key']}"
            if key not in seen:
                seen.add(key)
                print(f"  {snap['label']:20s}  {d['key']}")

    # Highlight critical diffs
    critical = []
    for snap in diffs:
        for d in snap["diffs"]:
            if d["key"] in ("gate", "conservation", "probe_score"):
                critical.append(f"{snap['label']}/{d['key']}")
    if critical:
        print(f"\n⚠ CRITICAL DIFFS (gate/conservation/scoring):")
        for c in critical:
            print(f"  → {c}")

    sys.exit(1 if critical else 0)


if __name__ == "__main__":
    main()
