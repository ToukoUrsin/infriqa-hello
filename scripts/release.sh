#!/usr/bin/env bash
# One release, start to finish: test + eval gate, deploy the same image to Infriqa (primary) and Fly.io (backup),
# canary both hosts, and append the outcome to ops/releases.jsonl (committed, so every release leaves a record).
# Why a script and not GitHub Actions: Actions is blocked on this GitHub account by a billing lock (see README, Operate).
# Needs: python with requirements.txt + pytest, data/catalog.sqlite (CI builds it from data/raw), fly CLI with FLY_API_TOKEN,
# and INFRIQA_TOKEN = the ID token of the signed-in Infriqa account (Infriqa's Free plan has no deploy key; the console's
# own Rebuild button calls the same endpoint).
set -euo pipefail
cd "$(dirname "$0")/.."
export VERSION=${1:?usage: scripts/release.sh v3}
STARTED=$(date -u +%FT%TZ)

python -m pytest -q tests
python -I eval/run.py rules /tmp/rules.json > /tmp/rules.txt
GATE=$(python -I -c "import json; s=json.load(open('/tmp/rules.json'))['summary']; assert s['correct_pct'] >= 78 and s['unsafe_pct'] <= 1.5, s; print(s['correct_pct'], s['unsafe_pct'])")
echo "gate passed: rules-only correct/unsafe % = $GATE"

# Infriqa Managed (primary): POST the deploy, then poll until the pipeline reports COMPLETED.
# Infriqa keeps env vars from earlier deploys, so the drill switch is reset explicitly (LLM_DISABLED=0).
# OPS_KEY (from the environment) lets replays, drills and the canary tag their traffic; without it every request counts as web traffic.
BODY=$(python -I -c 'import json,os; print(json.dumps({"projectName":"infriqa-hello","environment":"dev","planId":"host_free","plan_id":"host_free","envVars":{"NODE_ENV":"production","PORT":"8080","LLM_DISABLED":"0","OPS_KEY":os.environ["OPS_KEY"],"APP_VERSION":os.environ["VERSION"]}}))')
CORR=$(curl -fsS -X POST https://infriqa.ai/api/deploy-infriqa -H "Authorization: Bearer $INFRIQA_TOKEN" -H 'Content-Type: application/json' \
  -d "$BODY" \
  | python -I -c "import json,sys; print(json.load(sys.stdin)['correlation_id'])")
for i in $(seq 1 60); do
  S=$(curl -fsS "https://infriqa.ai/api/deploy-infriqa/status/$CORR" -H "Authorization: Bearer $INFRIQA_TOKEN" | tr -d '\\')
  if echo "$S" | grep -q '"phase":"COMPLETED"'; then break; fi
  if echo "$S" | grep -q '"status":"failed"'; then echo "Infriqa deploy failed: $CORR"; exit 1; fi
  sleep 15
done

# Fly.io (backup host, same Dockerfile)
fly deploy --remote-only --ha=false -a hk-infriqa-design-build-o --build-arg APP_VERSION="$VERSION"

CANARY=$(scripts/canary.sh | tail -1)
mkdir -p ops
python -I - "$VERSION" "$STARTED" "$CORR" "$GATE" "$CANARY" "$(git rev-parse --short HEAD)" >> ops/releases.jsonl <<'PY'
import json, sys, datetime
v, started, corr, gate, canary, sha = sys.argv[1:]
print(json.dumps({"version": v, "commit": sha, "started": started, "finished": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "gate_rules_correct_unsafe_pct": gate, "infriqa_deploy": corr, "fly": "deployed", "canary": canary}))
PY
echo "release $VERSION recorded in ops/releases.jsonl"
