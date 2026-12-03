#!/usr/bin/env bash
# Same check as .github/workflows/canary.yml, for running by hand: readiness + one known prescription on both hosts, under 15 s.
set -e
for base in https://hk-infriqa-design-build-o.fly.dev https://infriqa-hello-dev.infriqa.ai; do
  echo "== $base  $(date -u +%FT%TZ)"
  curl -sf --retry 3 --retry-delay 5 -m 60 $base/readyz; echo
  start=$(date +%s%N)
  curl -sf -m 60 -X POST $base/api/match -H 'content-type: application/json' -d '{"text":"Glycomet GP 2 1-0-1\nTelma 40 1-0-0\nRosuvas 10 0-0-1","source":"canary"}' > /tmp/canary_out.json
  ms=$(( ($(date +%s%N) - start) / 1000000 )); echo "latency_ms=$ms"
  python3 -I -c "import json; d=json.load(open('/tmp/canary_out.json')); s=[i['status'] for i in d['items']]; c=[i['ja']['code'] for i in d['items']]; print(d['mode'], s, c); assert s==['same']*3 and c==['34','300','759'], d"
  test $ms -lt 15000 && echo PASS
done