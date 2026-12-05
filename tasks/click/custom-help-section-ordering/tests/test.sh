#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier || exit 70
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json || exit 70
cd /app || exit 70
(
python -m pytest -q -p no:cacheprovider /tests/test_feature.py
)
status=$?
case "$status" in
  0) printf '1\n' > /logs/verifier/reward.txt;;
  1) printf '0\n' > /logs/verifier/reward.txt;;
  *) exit "$status";;
esac
