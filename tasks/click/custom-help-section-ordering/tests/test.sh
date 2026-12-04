#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
cd /app
python -m pytest /tests/test_feature.py -q -p no:cacheprovider --tb=short
status=$?
if [ "$status" -eq 0 ]; then
  echo 1 > /logs/verifier/reward.txt
elif [ "$status" -eq 1 ]; then
  echo 0 > /logs/verifier/reward.txt
else
  exit "$status"
fi
