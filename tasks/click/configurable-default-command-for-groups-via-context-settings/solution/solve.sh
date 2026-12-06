#!/bin/bash
set -euo pipefail
cd /app
patch -p1 --batch --forward < /solution/feature.patch
