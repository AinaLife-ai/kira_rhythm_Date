#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
FW_312=${FW_312:-/var/minis/shared/kira312}
FW_320=${FW_320:-/var/minis/shared/kira320}
FW_330=${FW_330:-/var/minis/shared/kira330}
FW_340=${FW_340:-/var/minis/shared/kira340}
for FW in "$FW_312" "$FW_320" "$FW_330" "$FW_340"; do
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
