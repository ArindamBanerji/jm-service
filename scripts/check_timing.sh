#!/bin/bash
# CI check: no direct datetime.now() comparisons outside timing.py
# See docs/timing_audit_v1.md for rationale
set -e
VIOLATIONS=$(grep -rn "datetime\.now(" hosted/jm_hosted/ --include="*.py" \
  | grep -v "timing\.py" \
  | grep -v "# TIMING-SAFE" \
  | grep -v "__pycache__" \
  | grep -E "(<=|>=|<|>|==)[[:space:]]*datetime\.now|datetime\.now.*(<|>|=)" \
  || true)
if [ -n "$VIOLATIONS" ]; then
  echo "TIMING VIOLATION: direct datetime.now() comparison found outside timing.py"
  echo "$VIOLATIONS"
  echo ""
  echo "Use jm_hosted.timing.is_not_future() or mark with # TIMING-SAFE comment"
  exit 1
fi
echo "Timing check passed"
