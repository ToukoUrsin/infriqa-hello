#!/usr/bin/env bash
# Same check as .github/workflows/canary.yml, for running by hand: wake + readiness, then one known prescription on both hosts.
# Both hosts scale to zero when idle, so the first request after idle includes a cold start (wake_ms); the match must
# then answer in under 15 s with the three known Jan Aushadhi codes.
set -e
summary=""
for base in https://infriqa-hello-dev.infriqa.ai https://hk-infriqa-design-build-o.fly.dev; do
  echo "== $base  $(date -u +%FT%TZ)"
  t0=$(date +%s%N)
  curl -sf --retry 5 --retry-delay 5 --retry-all-errors -m 90 $base/readyz; echo
  wake=$(( ($(date +%s%N) - t0) / 1000000 ))
  start=$(date +%s%N)
  curl -sf -m 60 -X POST $base/api/match -H 'content-type: application/json' -H "x-ops-key: ${OPS_KEY:-}" -d '{"text":"Glycomet GP 2 1-0-1\nTelma 40 1-0-0\nRosuvas 10 0-0-1","source":"canary"}' > /tmp/canary_out.json
  ms=$(( ($(date +%s%N) - start) / 1000000 )); echo "wake_ms=$wake match_ms=$ms"
  python3 -I -c "import json; d=json.load(open('/tmp/canary_out.json')); s=[i['status'] for i in d['items']]; c=[i['ja']['code'] for i in d['items']]; print(d['version'], d['mode'], s, c); assert s==['same']*3 and c==['34','300','759'], d; assert not d['mode'].startswith('fallback'), 'model path is off: '+d['mode']"
  test $ms -lt 15000
  summary="$summary ${base#https://} PASS wake_ms=$wake match_ms=$ms;"
done
echo "canary$summary"
