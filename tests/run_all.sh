#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
# Compatibility matrix: minimum supported core (3.1.2), the previous stable
# release (3.4.2) and the current latest (3.5.0). Older intermediate builds are
# skipped on purpose: they share the same 3.x plugin APIs and add hours without
# covering a boundary the two ends do not already cover.
FW_312=${FW_312:-/var/minis/shared/kira312}
FW_340=${FW_340:-/var/minis/shared/kira340}
FW_350=${FW_350:-/var/minis/shared/kira350}
for FW in "$FW_312" "$FW_340" "$FW_350"; do
  if [ ! -d "$FW" ]; then
    echo "=== KRD $FW (skipped: framework not found) ==="
    continue
  fi
  echo "=== KRD $FW ==="
  cd "$FW"
  PYTHONPATH="$FW:$ROOT" python3 -m pytest -q "$ROOT/tests"
  PYTHONPATH="$FW" python3 "$ROOT/tests/framework_smoke.py" "$FW" "$ROOT"
  PYTHONPATH="$FW" python3 "$ROOT/tests/framework_e2e.py" "$FW" "$ROOT"
  PYTHONPATH="$FW" python3 "$ROOT/tests/api_integration.py" "$FW" "$ROOT"
  PYTHONPATH="$ROOT:$FW" python3 -P -m tests.stress_audit
done
cd "$ROOT"
find "$ROOT" -type d -name '__pycache__' -exec rm -rf {} +
python3 tests/audit_contract.py .
python3 -m pyflakes main.py krd/*.py tests/*.py
for file in web/js/*.js; do node --check "$file"; done
node tests/pet_logic_test.js
echo 'ALL KRD CHECKS PASSED'
